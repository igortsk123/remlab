// Сроки хранения пробы (план agent-trial-01, T-A; поправки Codex 09.11 — ICO storage limitation). Зовёт
// `modules/retention/run.ts:runRetention` в своей транзакции под замком. Порядок: зависшие → failed/stale; файлы по
// `expires_at` (ошибка удаления оставляет ссылку — повтор в следующий раз); результаты по `result_expires_at` →
// «надгробие» `expired` без данных (страница 410); старые надгробия — удалить; сироты `.part` и файлы без записи — удалить.

import { promises as fs } from "node:fs";
import path from "node:path";
import { sql, type SQL } from "drizzle-orm";
import type { db } from "@/lib/db";
import { TRIAL_ABANDON_HOURS, TRIAL_STALE_HOURS, TRIAL_TOMBSTONE_DAYS, trialDir, trialFileHours, trialKeepSourceForTour, trialResultDays } from "@/lib/trial/config";
import { accessLogDays, accessLogOn } from "@/lib/trial/access-log";
import { removeBundles } from "@/lib/trial/bundle";
import { settleIfOn } from "@/lib/partner-api/settle";
import { CALL_LOST_AFTER_MS } from "@/lib/trial/read-calls";
import { leaseLive, notWaiting, terminalSet } from "@/lib/trial/sql";
import { INPUT_NAME_RE, PLAN_NAME_RE, PREVIEW_NAME_RE, planIdOf, planPath, previewName, previewPath, removeInput } from "@/lib/trial/storage";
import { TOKEN_RE } from "@/lib/token";

// Улучшатель плохих фото убран (17.12.2026), но на томе и в `trial_jobs.uluchsh_path` (051) могли остаться старые `<id>.uluchsh.webp`: уборка их ведёт по-прежнему.
const ULUCHSH_NAME_RE = /^[A-Za-z0-9_-]{22}\.uluchsh\.webp$/;

type Tx = Parameters<Parameters<ReturnType<typeof db>["transaction"]>[0]>[0];
export type TrialRetention = { kind: string; days: number | null; deleted: number; kept?: number };

const ORPHAN_AGE_MS = 3_600_000; // моложе часа может быть идущая загрузка
const q = async <T>(tx: Tx, s: SQL) => (await tx.execute(s)) as unknown as T[];

async function files(tx: Tx, now: Date, dir: string, rm: typeof fs.rm, keepForTour: boolean): Promise<{ deleted: number; kept: number }> {
  const at = now.toISOString();
  // хранение исходника готового тура до конца тура (Р2-текст, `trialKeepSourceForTour`): уходит вместе с результатом
  const tour = keepForTour ? sql`and (status <> 'done' or result_expires_at < ${at})` : sql``;
  const due = await q<{ id: string; input_path: string }>(tx, sql`select id, input_path from trial_jobs
    where input_path is not null and expires_at < ${at} ${tour} for update skip locked limit 1000`);
  const ok: string[] = [];
  for (const r of due) {
    try { await removeInput(dir, r.input_path, rm); ok.push(r.id); } catch { /* нет прав / занят — повторим */ }
  }
  if (ok.length) {
    await tx.execute(sql`update trial_jobs set input_path = null, input_deleted_at = now()
      where id in (${sql.join(ok.map((id) => sql`${id}`), sql`, `)})`);
  }
  return { deleted: ok.length, kept: due.length - ok.length };
}

async function orphans(tx: Tx, now: Date, dir: string): Promise<number> {
  const names = await fs.readdir(dir).catch(() => [] as string[]);
  const old: string[] = [];
  for (const n of names) {
    if (!n.endsWith(".part") && !INPUT_NAME_RE.test(n) && !PREVIEW_NAME_RE.test(n) && !PLAN_NAME_RE.test(n) && !ULUCHSH_NAME_RE.test(n)) continue;
    const st = await fs.lstat(path.join(dir, n)).catch(() => null);
    if (st && st.mtimeMs < now.getTime() - ORPHAN_AGE_MS) old.push(n);
  }
  const finals = old.filter((n) => INPUT_NAME_RE.test(n) || PREVIEW_NAME_RE.test(n) || ULUCHSH_NAME_RE.test(n));
  const list = sql.join(finals.map((n) => sql`${n}`), sql`, `);
  const known = finals.length
    ? new Set((await q<{ name: string }>(tx, sql`select input_path as name from trial_jobs where input_path in (${list})
        union select preview_path from trial_jobs where preview_path in (${list})
        union select uluchsh_path from trial_jobs where uluchsh_path in (${list})`)).map((r) => r.name))
    : new Set<string>();
  // план Этажей (`<id>.plan.json` и исходный `<id>.plan-orig.json`, С4) колонки не имеет: свой, пока задание живо (не надгробие)
  const planIds = [...new Set(old.filter((n) => PLAN_NAME_RE.test(n)).map(planIdOf))];
  if (planIds.length) {
    const alive = await q<{ id: string }>(tx, sql`select id from trial_jobs where status <> 'expired' and id in (${sql.join(planIds.map((i) => sql`${i}`), sql`, `)})`);
    const live = new Set(alive.map((r) => r.id));
    for (const n of old) if (PLAN_NAME_RE.test(n) && live.has(planIdOf(n))) known.add(n);   // и файлы версий доработки (`<id>.plan.v<N>.json`, Z44)
  }
  let n = 0;
  for (const name of old) {
    if (known.has(name)) continue;
    if (await fs.rm(path.join(dir, name), { force: true }).then(() => true, () => false)) n++;
  }
  return n;
}

/** Папки данных страницы (`<id>/`) без живого задания старше часа: записи нет, или надгробие, а удаление в свой срок не удалось (повтор здесь). */
async function orphanBundleDirs(tx: Tx, now: Date, dir: string, rm: typeof fs.rm): Promise<number> {
  const names = (await fs.readdir(dir).catch(() => [] as string[])).filter((n) => TOKEN_RE.test(n));
  const old: string[] = [];
  for (const n of names) {
    const st = await fs.lstat(path.join(dir, n)).catch(() => null);
    if (st && st.isDirectory() && st.mtimeMs < now.getTime() - ORPHAN_AGE_MS) old.push(n);
  }
  if (!old.length) return 0;
  const alive = new Set((await q<{ id: string }>(tx, sql`select id from trial_jobs where status <> 'expired'
    and id in (${sql.join(old.map((n) => sql`${n}`), sql`, `)})`)).map((r) => r.id));
  let n = 0;
  for (const id of old) {
    if (alive.has(id)) continue;
    if (await removeBundles(dir, id, rm).then(() => true, () => false)) n++;
  }
  return n;
}

export async function trialRetention(tx: Tx, now: Date, env = process.env, rm: typeof fs.rm = fs.rm): Promise<TrialRetention[]> {
  const dir = trialDir(env);
  // ждущее «Далее» (С1, Э2) — не зависшее; после «Далее» сутки считаются от нажатия (`komnaty_at`), а не от загрузки
  const stale = await q<{ id: string }>(tx, sql`update trial_jobs set status = 'failed', error_code = 'stale', ${terminalSet(env)}
    where status in ('queued', 'running') and ${notWaiting()}
      and coalesce(komnaty_at, created_at) < ${new Date(now.getTime() - TRIAL_STALE_HOURS * 3_600_000).toISOString()}
      and not ${leaseLive(sql`trial_jobs`)}
      and not exists (select 1 from read_calls c where c.job_id = trial_jobs.id and c.state in ('chosen', 'sent', 'answered')
        and c.opened_at > ${new Date(now.getTime() - CALL_LOST_AFTER_MS).toISOString()})
    returning id`);   // Z195-Э2 (Астра § 4 п. 4): задание с живой арендой или открытым платным вызовом не закрываем — оплаченное чтение не терять
  if (stale.length) await settleIfOn(tx, sql.join(stale.map((r) => sql`${r.id}`), sql`, `));   // задание партнёра API — возврат резерва
  // брошенное ожидание «Далее» у задания партнёра (кабинет, /try за входом): 72 ч от загрузки → failed/abandoned, резерв возвращается (Z177, зона В)
  const abandoned = await q<{ id: string }>(tx, sql`update trial_jobs set status = 'failed', error_code = 'abandoned', komnaty_state = null, ${terminalSet(env)}
    where status in ('queued', 'running') and komnaty_state = 'wait' and partner_id is not null
      and created_at < ${new Date(now.getTime() - TRIAL_ABANDON_HOURS * 3_600_000).toISOString()}
    returning id`);
  if (abandoned.length) await settleIfOn(tx, sql.join(abandoned.map((r) => sql`${r.id}`), sql`, `));
  const f = await files(tx, now, dir, rm, trialKeepSourceForTour(env));
  const results = await q<{ id: string }>(tx, sql`update trial_jobs set status = 'expired', result = null, result_hash = null,
      listing_text = null, preview_path = null, uluchsh_path = null, zadaniya = null, input_hash = null, error_detail = null, lease_token = null, bundle_version = 0, bundle_hash = null,
      edit_key_enc = null
    where status in ('done', 'failed', 'cancelled') and input_path is null and result_expires_at < ${now.toISOString()} returning id`);
  // текст агента «размеры своими словами» (Р2-текст) не переживает результат, даже если пересборка так и не дошла до воркера
  await tx.execute(sql`update trial_rebuilds r set listing_text = null from trial_jobs j
    where j.id = r.job_id and j.status = 'expired' and r.listing_text is not null`);
  let bundlesKept = 0;
  for (const r of results) { // данные страницы, превью чертежа, старый улучшенный лист (С3) и план Этажей уходят вместе с результатом; не вышло — повторят `orphanBundleDirs`/`orphans`
    await removeBundles(dir, r.id, rm).catch(() => { bundlesKept++; });
    const pv = previewPath(dir, previewName(r.id));
    if (pv) await rm(pv, { force: true }).catch(() => undefined);
    const ulName = `${r.id}.uluchsh.webp`;
    if (ULUCHSH_NAME_RE.test(ulName)) await rm(path.join(dir, ulName), { force: true }).catch(() => undefined);
    for (const o of [false, true]) {
      const pl = planPath(dir, r.id, o);
      if (pl) await rm(pl, { force: true }).catch(() => undefined);
    }
    for (const n of await fs.readdir(dir).catch(() => [] as string[])) {   // планы версий доработки (Z44)
      if (n.startsWith(`${r.id}.plan.v`) && PLAN_NAME_RE.test(n)) await rm(path.join(dir, n), { force: true }).catch(() => undefined);
    }
  }
  const tomb = await q<{ id: string }>(tx, sql`delete from trial_jobs where status = 'expired'
    and result_expires_at < ${new Date(now.getTime() - TRIAL_TOMBSTONE_DAYS * 86_400_000).toISOString()} returning id`);
  // журнал доступа для админа (T-20261223-admin-klyuchi, ✅337): 365 дней, дольше задания. Стираем всегда (и после выключения — старые
  // строки уходят по сроку), а строкой в отчёт — только когда журнал включён или было что стирать: выключено — отчёт как на origin/main
  // (TG 4963 «/try как было»; тест `try-kak-bylo.test.ts` API партнёров сверяет отчёт уборки целиком).
  const logDays = accessLogDays(env);
  const logGone = await q<{ id: string }>(tx, sql`delete from trial_access_log where at < ${new Date(now.getTime() - logDays * 86_400_000).toISOString()} returning id`);
  return [
    { kind: "trial_stale", days: null, deleted: stale.length },
    { kind: "trial_files", days: Math.ceil(trialFileHours(env) / 24), deleted: f.deleted, kept: f.kept },
    { kind: "trial_results", days: trialResultDays(env), deleted: results.length },
    { kind: "trial_bundles", days: trialResultDays(env), deleted: results.length - bundlesKept, kept: bundlesKept },
    { kind: "trial_tombstones", days: TRIAL_TOMBSTONE_DAYS, deleted: tomb.length },
    ...(accessLogOn(env) || logGone.length ? [{ kind: "trial_access_log", days: logDays, deleted: logGone.length }] : []),
    { kind: "trial_orphans", days: null, deleted: (await orphans(tx, now, dir)) + (await orphanBundleDirs(tx, now, dir, rm)) },
  ];
}
