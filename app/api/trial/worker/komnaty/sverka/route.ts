import { TRIAL_KOMNATY_MAX_BYTES, trialWorkerKomnatySverkaIn } from "@/contracts/trial";
import { workerGuard } from "@/lib/trial/auth";
import { fail, parseBody, trialJson } from "@/lib/trial/http";
import { sverkaKomnaty } from "@/lib/trial/repo-komnaty";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// /try, T-try-bystro-tablica (владелец TG 2265–2276): таблица комнат уходит на экран сразу, OCR листа (только подсветка) считается в фоне
// (`tools/floorplan/try_etazhi.py sverka`). Досчитал — шлёт сюда тот же документ с жёлтыми «проверьте»: меняем, пока задание ждёт «Далее».
// 425 — таблица ещё не у сервера (сверка повторит), 409 — «Далее» уже нажато, 422 — другие строки.
export async function POST(req: Request): Promise<Response> {
  const denied = workerGuard(req);
  if (denied) return denied;
  const body = await parseBody(req, trialWorkerKomnatySverkaIn, TRIAL_KOMNATY_MAX_BYTES);
  if (body instanceof Response) return body;
  const r = await sverkaKomnaty(body.id, body.doc);
  return r.ok ? trialJson({ ok: true }) : fail(r.status, r.error);
}
