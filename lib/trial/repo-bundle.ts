// Промежуточные версии данных страницы (план agent-trial-08, задача А; поправки Codex 09.11). Публикация — транзакция под блокировкой строки:
// проверка аренды → файл новой версии (целиком, подменой) → одним огороженным UPDATE манифест `bundle_version` + `result_version`. Читатель
// видит только версию из строки, поэтому файл без записи никому не виден; чужой или просроченный воркер не доходит до записи файла.
// Повтор того же содержимого — без новой версии. Задание не завершается: `acceptResult` остаётся единственным путём в `done`.

import { sql } from "drizzle-orm";
import type { TrialBundleIn } from "@/contracts/trial-bundle";
import { db } from "@/lib/db";
import { pruneBundles, readBundle, writeBundle } from "@/lib/trial/bundle";
import { enqueueFonPhotos, fonFotoOn } from "@/lib/trial/auto-photos-fon";
import { validId } from "@/lib/trial/http";
import { fence, spentSet } from "@/lib/trial/repo-worker";
import { rows } from "@/lib/trial/sql";
import { trialDir } from "@/lib/trial/config";
import { ensureJobRelease } from "@/lib/trial/tour-bundle";

export const KEEP_VERSIONS = 2; // предыдущая остаётся: страница могла только что узнать её номер

/** `release` — закрепление страницы тура (`ensureJobRelease`): "failed" — версия данных принята, но тур не откроется, пока не закрепят. */
export type Published = { version: number; repeated: boolean; release?: "pinned" | "exists" | "failed" };
type Row = { bundle_version: number; bundle_hash: string | null; result_version: number };

/** После принятой версии: у задания должна быть закреплённая страница (ведущий 09.11: без неё тур на проде не откроется). Сбой
 *  закрепления версию данных не отменяет — код в ответе воркеру и строка в журнале приложения; следующая публикация попробует снова. */
export async function pinAfterPublish(id: string, dir: string, pin = ensureJobRelease): Promise<"pinned" | "exists" | "failed"> {
  try {
    return await pin(id, dir);
  } catch (e) {
    console.error(`trial ${id}: release_pin_failed ${e instanceof Error ? e.message : String(e)}`.slice(0, 500));
    return "failed";
  }
}

export async function publishBundle(
  f: Pick<TrialBundleIn, "id" | "attempt" | "leaseToken" | "spentUsd">, json: string, hash: string, dir = trialDir(),
  pin = ensureJobRelease,
): Promise<Published | "lease_lost"> {
  const out = await db().transaction(async (tx): Promise<Published | "lease_lost"> => {
    const got = (await tx.execute(sql`select bundle_version, bundle_hash, result_version from trial_jobs where ${fence(f)} for update`)) as unknown as Row[];
    const cur = got[0];
    if (!cur) return "lease_lost";
    if (cur.bundle_version > 0 && cur.bundle_hash === hash) return { version: cur.bundle_version, repeated: true };
    const next = cur.result_version + 1;
    await writeBundle(dir, f.id, next, json);
    // строка под замком: claim (skip locked) и heartbeat ждут запись файла; неудача UPDATE/коммита — файл без записи никому не виден
    const done = (await tx.execute(sql`update trial_jobs set result_version = ${next}, bundle_version = ${next}, bundle_hash = ${hash},
        ${spentSet(f.spentUsd)} where ${fence(f)} returning id`)) as unknown as { id: string }[];
    if (!done.length) return "lease_lost";
    // Z30 Ф6 «фото сразу»: мебель опубликована, пока риелтор проверяет планировку — автофото в очередь той же транзакцией (выключатель `foto_srazu`, выкл — ничего; сбой не ломает публикацию)
    if (fonFotoOn()) await enqueueFonPhotos(tx, { jobId: f.id, version: next, json }).catch((e: unknown) => console.error(`[trial-fon-foto] ${f.id}: ${e instanceof Error ? e.message : String(e)}`.slice(0, 400)));
    return { version: next, repeated: false };
  });
  if (out === "lease_lost") return out;
  if (!out.repeated) await pruneBundles(dir, f.id, out.version - KEEP_VERSIONS + 1).catch(() => undefined);
  return { ...out, release: await pinAfterPublish(f.id, dir, pin) };
}

type Info = { status: string; bundle_version: number; past_term: boolean };

/** Версия для опроса: undefined — нет задания; "expired" — снято по сроку (410); "not_ready" — ещё не публиковалось. */
export async function bundleInfo(id: string): Promise<{ version: number } | "expired" | "not_ready" | undefined> {
  const [r] = await rows<Info>(sql`select status, bundle_version, coalesce(result_expires_at < now(), false) as past_term from trial_jobs where id = ${id}`);
  if (!r) return undefined;
  if (r.status === "expired" || r.past_term) return "expired";
  return r.bundle_version > 0 ? { version: r.bundle_version } : "not_ready";
}

export type LatestBundle = { version: number; json: string } | "not_ready" | "expired";

/** ЕДИНСТВЕННОЕ чтение данных страницы: последняя опубликованная версия задания. Страница получает `json` как `demo-data.json`, путь наружу не нужен.
 *  Неверный id, нет задания, нет публикации — `not_ready` (наружу 404); снято по сроку — `expired` (410). Файл мог смениться между строкой и чтением — один повтор. */
export async function latestBundle(id: string, dir = trialDir()): Promise<LatestBundle> {
  if (!validId(id)) return "not_ready";
  for (let tries = 0; tries < 2; tries++) {
    const info = await bundleInfo(id);
    if (!info || info === "not_ready") return "not_ready";
    if (info === "expired") return "expired";
    const json = await readBundle(dir, id, info.version);
    if (json !== null) return { version: info.version, json };
  }
  return "not_ready";
}
