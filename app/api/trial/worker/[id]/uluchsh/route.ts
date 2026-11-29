import { TRIAL_ZADANIE_MAX } from "@/contracts/trial";
import { ULUCHSH_MAX, trialUluchshIn } from "@/contracts/trial-uluchsh";
import { workerGuard } from "@/lib/trial/auth";
import { fail, parseBody, trialJson, validId } from "@/lib/trial/http";
import { saveUluchsh } from "@/lib/trial/repo-uluchsh";
import { saveZadaniya } from "@/lib/trial/repo-zadaniya";
import { sniffMime } from "@/lib/trial/storage";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// /try С3 улучшатель (план try-uluchshatel-01): воркер DEV шлёт состояние шага (wait/ok/fail/off + причина) и картинку улучшенного WEBP
// (`tools/floorplan/try_uluchshatel.py:otpravit`). Bearer воркера, только WEBP по первым байтам, задание с живым туром. Аренда не нужна (как у превью
// чертежа, `../source/route.ts`): шаг идёт до «Далее», пока задание ждёт таблицу. Повтор безвреден — тот же файл `<id>.uluchsh.webp`.
// + задание, как ушло (до TRIAL_ZADANIE_MAX знаков, UTF-8 до 4 байт): кнопка «Задание» в окне Э2 (совет 110 § 1) — к заданиям владельца (`saveZadaniya`)
const BODY_MAX = Math.ceil((ULUCHSH_MAX * 4) / 3) + 16 * 1024 + TRIAL_ZADANIE_MAX * 4;

export async function POST(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const denied = workerGuard(req);
  if (denied) return denied;
  const { id } = await ctx.params;
  const body = await parseBody(req, trialUluchshIn, BODY_MAX);
  if (body instanceof Response) return body;
  if (!validId(id) || body.id !== id) return fail(404, "not_found");
  let webp: Buffer | null = null;
  if (body.webp !== undefined) {
    webp = Buffer.from(body.webp, "base64");
    if (webp.length > ULUCHSH_MAX) return fail(413, "too_large");
    if (sniffMime(webp.subarray(0, 16)) !== "image/webp") return fail(415, "not_webp");
  }
  // задание — до состояния: страница перечитывает задания, увидев ok/fail, и не должна застать «готово» без задания
  if (body.zadanie) await saveZadaniya(id, [body.zadanie]);
  const r = await saveUluchsh(id, body.state, body.why ?? null, webp);
  if (!r.ok) return fail(r.error === "not_found" ? 404 : 410, r.error);
  return trialJson({ ok: true });
}
