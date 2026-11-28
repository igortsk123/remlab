import { TRIAL_ASK_SHEET_MAX_BASE64, trialAskIn } from "@/contracts/trial";
import { workerGuard } from "@/lib/trial/auth";
import { fail, parseBody, trialJson } from "@/lib/trial/http";
import { acceptWorkerAsk } from "@/lib/trial/repo-ask";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Вопрос человеку про площади (план try-ploshchadi-01): читатель подписей (`labels4`) лёг в кэш — воркер присылает экран и названные комнаты
// (+ лист JPEG), пока основное чтение идёт дальше. Аренда задания та же; 409 — потеряна (воркер бросает задание, как на heartbeat).
// Первый вопрос остаётся; повтор после сбоя — 200 `stored: false`. Файлы в папке задания, базы нет.
export async function POST(req: Request): Promise<Response> {
  const denied = workerGuard(req);
  if (denied) return denied;
  const body = await parseBody(req, trialAskIn, TRIAL_ASK_SHEET_MAX_BASE64 + 16 * 1024);
  if (body instanceof Response) return body;
  const r = await acceptWorkerAsk(body);
  return r.ok ? trialJson({ ok: true, stored: r.stored }) : fail(r.status, r.error);
}
