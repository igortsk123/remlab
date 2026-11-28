// «Спросить площади» (план try-ploshchadi-01): приём вопроса от воркера и ответа человека. Вопрос и состояние ответа — файлы папки задания
// (`ask-store.ts`), числа человека идут пересборкой того же вида `listing` (`repo-listing.ts`, источник `person`) — пересчёт по кэшу, без
// нового платного чтения. Основное чтение человека не ждёт: вопрос приходит, пока план читается, ответ принимается и до `done`.

import { sql } from "drizzle-orm";
import type { TrialAreasIn, TrialAskIn } from "@/contracts/trial";
import { trialDir } from "@/lib/trial/config";
import { editKeyMatches } from "@/lib/trial/edit-key";
import { checkAreas, type Doubt, type Person } from "@/lib/trial/areas-check";
import { putAsk, readAreasState, readAsk, writeAreasState } from "@/lib/trial/ask-store";
import { askListing } from "@/lib/trial/repo-listing";
import { fence } from "@/lib/trial/repo-worker";
import { rows } from "@/lib/trial/sql";

/** Лист для экрана — JPEG, не больше столько (после base64-разбора): экран показывает его на телефоне. */
export const ASK_SHEET_MAX_BYTES = 600_000;
const JPEG_MAGIC = Buffer.from([0xff, 0xd8, 0xff]);

export type WorkerAsk = { ok: true; stored: boolean } | { ok: false; status: number; error: string };

/** Вопрос воркера под ТЕКУЩЕЙ арендой задания; первый вопрос остаётся (`stored: false` — уже был). */
export async function acceptWorkerAsk(inp: TrialAskIn, dir = trialDir()): Promise<WorkerAsk> {
  const [held] = await rows<{ id: string }>(sql`select id from trial_jobs where ${fence(inp)}`);
  if (!held) return { ok: false, status: 409, error: "lease_lost" };
  let sheet = inp.sheet;
  if (sheet) {
    const buf = Buffer.from(sheet, "base64");
    if (buf.length > ASK_SHEET_MAX_BYTES || buf.length < 100 || !buf.subarray(0, 3).equals(JPEG_MAGIC)) sheet = undefined;   // плохая картинка — вопрос без неё
  }
  return { ok: true, stored: await putAsk(dir, inp.id, inp.ask, sheet) };
}

export type AreasAnswer =
  | { ok: true; state: "sent" | "skipped"; repeated: boolean }
  | { ok: false; status: number; error: string; doubt?: Doubt };

/** Ответ человека: «Пропустить» или числа. Числа проверяются (`areas-check.ts`); сомнение («сумма больше общей», «втрое от листа») — 409
 *  `check_figures` с номерами комнат, повтор с `force: true` принимает как есть, но с пометкой «сомнительно» в пересборке. */
export async function answerAreas(id: string, inp: TrialAreasIn, env = process.env, dir = trialDir(env)): Promise<AreasAnswer> {
  const [job] = await rows<{ edit_key_hash: string | null; expired: boolean }>(sql`select edit_key_hash,
      status = 'expired' or coalesce(result_expires_at < now(), false) as expired from trial_jobs where id = ${id}`);
  if (!job) return { ok: false, status: 404, error: "not_found" };
  if (job.expired) return { ok: false, status: 410, error: "expired" };
  if (!editKeyMatches(inp.k, job.edit_key_hash)) return { ok: false, status: 403, error: "forbidden" };
  const prior = await readAreasState(dir, id);
  if (inp.skip) {
    if (prior) return { ok: true, state: prior, repeated: true };              // уже ответил — «Пропустить» ничего не отменяет
    await writeAreasState(dir, id, "skipped");
    return { ok: true, state: "skipped", repeated: false };
  }
  // вопроса может не быть (на листе хватало цифр или воркер ещё не прислал): общую площадь принимаем всегда, комнаты — только названные в вопросе
  const ask = (await readAsk(dir, id))?.doc ?? { v: 1 as const, screen: "total" as const, rooms: [], found: 0, figures: 0, named: 0, cyr: false };
  const c = checkAreas(ask, { total: inp.total, rooms: inp.rooms });
  if (!c.ok) return { ok: false, status: c.error === "empty" ? 400 : 422, error: c.error };
  if (c.doubt && inp.force !== true) return { ok: false, status: 409, error: "check_figures", doubt: c.doubt };
  const person: Person = c.person;
  const r = await askListing(id, { k: inp.k, request_id: inp.request_id, text: JSON.stringify(person) }, env, { person: true });
  if (!r.ok) return { ok: false, status: r.status, error: r.error };
  await writeAreasState(dir, id, "sent");
  return { ok: true, state: "sent", repeated: r.repeated };
}
