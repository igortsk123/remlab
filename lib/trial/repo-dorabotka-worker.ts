// Транспорт воркера для «Поправить рамкой» (Z44 К10): строки очереди `trial_rebuilds.kind='oblast'`, которые ставит К4 (`repo-dorabotka.ts`).
// claim/heartbeat/fail — общие (`repo-rebuild-worker.ts`, ветка `oblast`); здесь: данные для воркера под арендой (`leasedOblastInput`), приём журнала правки
// на том сайта (`saveOblastZhurnal`) и публикация версии (`publishOblast`).
//
// Порядок воркера: claim → `GET …/oblast` (план показанной версии, история), `…/input` (лист), `…/base` (тур) → правка → ЖУРНАЛ (`POST …/zhurnal`, и принятой,
// и сбойной правки) → publish (план версии кладёт сам сервер: номер версии знает только он) | fail. Версия НЕ публикуется, пока журнала на томе нет
// (условие владельца: «каждая правка логируется целиком»).
// Публикация — одна транзакция под замком строки очереди и задания: `base_version` ещё текущая (иначе `stale`) → файл тура и план версии → задание
// (`bundle_version`/`result_version`/`result`) → строка очереди `done` + `trial_dorabotki.result_version`. Повтор того же тела той же аренды — успех без новой версии.

import { createHash, randomBytes } from "node:crypto";
import { constants, promises as fs } from "node:fs";
import path from "node:path";
import { sql, type SQL } from "drizzle-orm";
import type { TrialOblastInput } from "@/contracts/trial-dorabotka-worker";
import { ZHURNAL_FILE_MAX_BYTES, ZHURNAL_FILES_MAX } from "@/contracts/trial-dorabotka-worker";
import type { TrialRebuildLease } from "@/contracts/trial";
import { db } from "@/lib/db";
import { bundleDir, pruneBundles, writeBundle } from "@/lib/trial/bundle";
import { trialDir } from "@/lib/trial/config";
import { dorabotkaEff, type DorabotkaRebuildStatus, type DorabotkaReshenie } from "@/lib/trial/dorabotka-limit";
import { KEEP_VERSIONS, pinAfterPublish, type Published } from "@/lib/trial/repo-bundle";
import { readOrigPlanText, readPlanText, readPlanVersionText } from "@/lib/trial/repo-plan";
import { editsOf, openingEditsOf, type NewResult } from "@/lib/trial/repo-rebuild-worker";
import { rows } from "@/lib/trial/sql";
import { writePlan } from "@/lib/trial/storage";
import { repinCurrentRelease } from "@/lib/trial/tour-bundle";

const PAPKA = "dorabotka";
const SOSTAV = "SOSTAV.json";
const nn = (n: number): string => String(n).padStart(2, "0");
const sha = (b: Buffer | string): string => createHash("sha256").update(b).digest("hex");

const fence = (f: TrialRebuildLease): SQL => sql`r.id = ${f.id} and r.kind = 'oblast' and r.status = 'running' and r.attempt = ${f.attempt}
  and r.lease_token = ${f.leaseToken} and r.lease_until > now()`;

type Mine = { job_id: string; nomer: number; oblasti: unknown; baza_version: number };
const mineOf = async (f: TrialRebuildLease): Promise<Mine | undefined> => (await rows<Mine>(sql`select r.job_id, d.nomer, d.oblasti, d.baza_version
    from trial_rebuilds r join trial_dorabotki d on d.rebuild_id = r.id where ${fence(f)}`))[0];

async function readText(p: string): Promise<string | null> {
  let h: fs.FileHandle;
  try { h = await fs.open(p, constants.O_RDONLY | constants.O_NOFOLLOW); } catch { return null; }
  try { return (await h.stat()).isFile() ? await h.readFile("utf8") : null; } finally { await h.close(); }
}
const isDir = async (p: string): Promise<boolean> => (await fs.lstat(p).catch(() => null))?.isDirectory() === true;

/** Папка журнала правки на томе сайта: `<том>/<id>/dorabotka/<NN>` (её читают К13/К14); null — id не годится. */
export const zhurnalDir = (dir: string, jobId: string, nomer: number): string | null => {
  const root = bundleDir(dir, jobId);
  return root ? path.join(root, PAPKA, nn(nomer)) : null;
};

/** Есть ли на томе целая запись журнала правки (папка с описью `SOSTAV.json`). */
export async function zhurnalEst(dir: string, jobId: string, nomer: number): Promise<boolean> {
  const p = zhurnalDir(dir, jobId, nomer);
  return p !== null && (await isDir(p)) && (await readText(path.join(p, SOSTAV))) !== null;
}

type HistRow = { nomer: number; reshenie: DorabotkaReshenie | null; rebuild_status: DorabotkaRebuildStatus | null; result_version: number | null };

/** Что воркеру нужно для правки под ТЕКУЩЕЙ арендой. "lease_lost" — аренды нет; "plan_missing" — плана страницы нет совсем (воркер: `sbor`).
 *  План показанной страницы: последняя ПРИНЯТАЯ правка по заданию → её план версии (`plan.v<N>`: после «Принять» он же текущий, но не полагаемся на то,
 *  что К4 это уже делает); иначе текущий план задания (нет принятых правок или все возвращены/отменены/сбойные — текущий не менялся), нет его — исходный.
 *  `istoriya` — прежние правки, дошедшие до «готово/принято», из журнала К3. */
export async function leasedOblastInput(f: TrialRebuildLease, dir = trialDir()): Promise<TrialOblastInput | "lease_lost" | "plan_missing"> {
  const m = await mineOf(f);
  if (!m) return "lease_lost";
  const prev = await rows<HistRow>(sql`select d.nomer, d.reshenie, r.status as rebuild_status, d.result_version from trial_dorabotki d
      left join trial_rebuilds r on r.id = d.rebuild_id where d.job_id = ${m.job_id} and d.nomer < ${m.nomer} order by d.nomer`);
  let text: string | null = null;
  for (const p of [...prev].reverse()) {
    if (p.result_version === null || dorabotkaEff(p.reshenie, p.rebuild_status) !== "prinyato") continue;
    text = await readPlanVersionText(m.job_id, p.result_version, dir);
    break;
  }
  text ??= (await readPlanText(m.job_id, dir)) ?? (await readOrigPlanText(m.job_id, dir));
  if (text === null) return "plan_missing";
  const istoriya: TrialOblastInput["istoriya"] = [];
  for (const p of prev) {
    const e = dorabotkaEff(p.reshenie, p.rebuild_status);
    if (e !== "gotovo" && e !== "prinyato") continue;
    const z = zhurnalDir(dir, m.job_id, p.nomer);
    if (!z) continue;
    const [ramki, do_, posle] = await Promise.all([readText(path.join(z, "03-ramki.json")), readText(path.join(z, "02-vektor-do.json")),
      readText(path.join(z, "07-vektor-posle.json"))]);
    if (ramki === null || do_ === null || posle === null) continue;
    try { istoriya.push({ nomer: p.nomer, ramki: JSON.parse(ramki), vektor_do: JSON.parse(do_), vektor_posle: JSON.parse(posle) }); } catch { /* запись побита — как нет */ }
  }
  return { ok: true, nomer: m.nomer, oblasti: m.oblasti, bazaVersion: m.baza_version, plan: JSON.parse(text) as unknown, istoriya,
    edits: await editsOf(m.job_id), openingEdits: await openingEditsOf(m.job_id) };
}

export type ZhurnalOut = { ok: true; repeated: boolean; papka: string } | { ok: false; error: "lease_lost" | "bad_journal" | "zhurnal_exists" | "write_failed"; detail?: string };
const NEEDED = [/^01-foto-lista\./, /^02-vektor-do\.json$/, /^03-ramki\.json$/, /^04-kommentarij\.txt$/, /^05-prompt\.txt$/, /^06-otvet-modeli\.txt$/,
  /^07-vektor-posle\.json$/, /^07-otchet-sliyaniya\.json$/, /^08-meta\.json$/];
const bad = (detail: string): ZhurnalOut => ({ ok: false, error: "bad_journal", detail });

/** Принять журнал правки от воркера и положить на том целиком (`<том>/<id>/dorabotka/<NN>`): сверка с описью `SOSTAV.json` (имена, размеры, sha256, все 9 частей),
 *  запись во временную папку рядом → fsync → `rename` (запись появляется целиком или не появляется). Повтор той же записи — успех; другая запись на тот же номер — отказ. */
export async function saveOblastZhurnal(f: TrialRebuildLease, files: Record<string, string>, dir = trialDir()): Promise<ZhurnalOut> {
  const m = await mineOf(f);
  if (!m) return { ok: false, error: "lease_lost" };
  const names = Object.keys(files);
  if (names.length > ZHURNAL_FILES_MAX || !names.includes(SOSTAV)) return bad("нет описи SOSTAV.json");
  const data = new Map<string, Buffer>();
  for (const n of names) {
    const b = Buffer.from(files[n]!, "base64");
    if (b.length > ZHURNAL_FILE_MAX_BYTES) return bad(`${n}: размер вне допустимого`);
    data.set(n, b);
  }
  let sostav: { nomer?: unknown; fajly?: Record<string, { bajt?: unknown; sha256?: unknown }> };
  try { sostav = JSON.parse(data.get(SOSTAV)!.toString("utf8")); } catch { return bad("опись не читается"); }
  if (sostav.nomer !== m.nomer) return bad(`номер в описи ${String(sostav.nomer)} — ждали ${m.nomer}`);
  const listed = Object.keys(sostav.fajly ?? {}).sort();
  const got = names.filter((n) => n !== SOSTAV).sort();
  if (listed.join("\n") !== got.join("\n")) return bad("файлы не совпадают с описью");
  for (const n of got) {
    const e = sostav.fajly![n]!;
    const b = data.get(n)!;
    if (e.bajt !== b.length || e.sha256 !== sha(b)) return bad(`${n}: размер или sha256 не сошлись`);
  }
  for (const re of NEEDED) if (!got.some((n) => re.test(n))) return bad(`нет части журнала ${re.source}`);
  const final = zhurnalDir(dir, m.job_id, m.nomer);
  if (!final) return bad("id задания не годится");
  const koren = path.dirname(final);
  const same = async (): Promise<boolean> => (await readText(path.join(final, SOSTAV))) === data.get(SOSTAV)!.toString("utf8");
  if (await isDir(final)) return (await same()) ? { ok: true, repeated: true, papka: final } : { ok: false, error: "zhurnal_exists" };
  const tmp = path.join(koren, `.${nn(m.nomer)}.${randomBytes(6).toString("hex")}.tmp`);
  let made = false;
  try {
    await fs.mkdir(koren, { recursive: true });
    await fs.mkdir(tmp);
    made = true;
    for (const [n, b] of data) {
      const h = await fs.open(path.join(tmp, n), constants.O_WRONLY | constants.O_CREAT | constants.O_EXCL | constants.O_NOFOLLOW, 0o640);
      try { await h.writeFile(b); await h.sync(); } finally { await h.close(); }
    }
    for (const [n, b] of data) if (sha(await fs.readFile(path.join(tmp, n))) !== sha(b)) throw new Error(`${n}: после записи содержимое не совпало`);
    await fs.rename(tmp, final);
    made = false;
  } catch (e) {
    if (made) await fs.rm(tmp, { recursive: true, force: true }).catch(() => undefined);
    if (await isDir(final) && (await same())) return { ok: true, repeated: true, papka: final };   // параллельный повтор успел раньше
    return { ok: false, error: "write_failed", detail: e instanceof Error ? e.message.slice(0, 300) : "ошибка записи" };
  }
  return { ok: true, repeated: false, papka: final };
}

export type OblastPublishOut = Published | "lease_lost" | "stale" | "result_unexpected" | "zhurnal_missing";

/** Итог правки → ОДНА новая версия страницы. "stale" — страница успела уйти от показанной версии: ничего не пишем, строка `failed/stale`.
 *  "zhurnal_missing" — записи журнала этой правки на томе нет: версию не публикуем (строка остаётся под арендой — воркер догружает журнал и повторяет).
 *  Без `result` версия всегда новая; с `result` и теми же байтами страницы и результата — «та же версия» (модель ничего не изменила). */
export async function publishOblast(
  f: TrialRebuildLease & { jobId: string; timings?: Record<string, number> }, json: string, hash: string, plan: unknown, zametki: string | undefined,
  result?: NewResult, dir = trialDir(), pin = repinCurrentRelease,
): Promise<OblastPublishOut> {
  const planText = JSON.stringify(plan);
  const out = await db().transaction(async (tx): Promise<OblastPublishOut> => {
    const ex = async <T>(q: SQL) => (await tx.execute(q)) as unknown as T[];
    const [cur] = await ex<{ job_id: string; base_version: number; kind: string; nomer: number | null; did: string | null }>(sql`select r.job_id, r.base_version, r.kind,
        d.nomer, d.id as did from trial_rebuilds r left join trial_dorabotki d on d.rebuild_id = r.id
        where r.id = ${f.id} and r.status = 'running' and r.attempt = ${f.attempt} and r.lease_token = ${f.leaseToken} and r.lease_until > now() for update of r`);
    if (!cur || cur.job_id !== f.jobId) {
      const [again] = await ex<{ result_version: number }>(sql`select result_version from trial_rebuilds where id = ${f.id} and job_id = ${f.jobId}
          and kind = 'oblast' and status = 'done' and attempt = ${f.attempt} and lease_token = ${f.leaseToken} and bundle_hash = ${hash}`);
      return again ? { version: again.result_version, repeated: true } : "lease_lost";
    }
    if (cur.kind !== "oblast" || cur.nomer === null || cur.did === null) return "result_unexpected";
    if (!(await zhurnalEst(dir, cur.job_id, cur.nomer))) return "zhurnal_missing";
    const [job] = await ex<{ status: string; bundle_version: number; result_version: number; bundle_hash: string | null; result_hash: string | null }>(sql`select status,
        bundle_version, result_version, bundle_hash, result_hash from trial_jobs where id = ${cur.job_id} for update`);
    if (!job || job.status !== "done" || job.bundle_version !== cur.base_version) {
      await tx.execute(sql`update trial_rebuilds set status = 'failed', error_code = 'stale', finished_at = now(), lease_until = null where id = ${f.id}`);
      return "stale";
    }
    const same = result !== undefined && job.bundle_hash === hash && job.result_hash === result.hash;
    const next = same ? job.bundle_version : job.result_version + 1;
    if (!same) {
      await writeBundle(dir, cur.job_id, next, json);
      await writePlan(dir, cur.job_id, planText, next);
      await tx.execute(sql`update trial_jobs set result_version = ${next}, bundle_version = ${next}, bundle_hash = ${hash}
          ${result ? sql`, result = ${result.json}::jsonb, result_hash = ${result.hash}` : sql``} where id = ${cur.job_id}`);
    }
    const prog = JSON.stringify({ done: 1, total: 1, ...(f.timings ? { timings: f.timings } : {}), ...(zametki ? { zametki } : {}) });
    await tx.execute(sql`update trial_rebuilds set status = 'done', bundle_hash = ${hash}, result_version = ${next}, finished_at = now(), lease_until = null,
        listing_text = null, progress = coalesce(progress, '{}'::jsonb) || ${prog}::jsonb where id = ${f.id}`);
    await tx.execute(sql`update trial_dorabotki set result_version = ${next} where id = ${cur.did}`);
    return { version: next, repeated: same };
  });
  if (typeof out === "string") return out;
  if (!out.repeated) await pruneBundles(dir, f.jobId, out.version - KEEP_VERSIONS + 1).catch(() => undefined);
  return { ...out, release: await pinAfterPublish(f.jobId, dir, pin) };
}
