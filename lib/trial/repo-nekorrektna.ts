// «Планировка некорректна» на /try (Z44, К13, слово владельца TG 6687): случай «обе правки рамкой истрачены, ни одна версия не годится» пишется
// в таблицу `trial_nekorrektnye` и копией на том рядом с заданием (`<том>/<id>/nekorrektna/`: байты версий, журналы правок К3, `snimok.json`) —
// чистки версий пакетов (`pruneBundles`) эту папку не трогают. Разбирает владелец на служебной странице (К14) через читатели ниже:
// `spisok`, `poluchit`, `razobrat` — интерфейс зафиксирован с p7; `sozdat` зовёт ручка (`app/api/trial/[id]/nekorrektna`).
//
// Запись — в ОДНОЙ транзакции под замком строки задания: строка таблицы + копия на диск (сперва во временную папку, потом `rename`);
// сбой диска откатывает строку (человек повторит «Да»). Нет журнала правки на томе — не ошибка: в снимке `zhurnal_dir: null` (и `zhurnal: "net"`,
// если журналов нет вовсе). Байтов версии нет (`KEEP_VERSIONS` оставляет две последние) — берётся вектор плана из журнала К3, иначе `plan_path: null`.

import { createHash, randomBytes } from "node:crypto";
import { constants, promises as fs } from "node:fs";
import path from "node:path";
import { sql } from "drizzle-orm";
import type {
  NekorrektnaDorabotka, NekorrektnaRecord, NekorrektnaSnimok, NekorrektnaStatus, NekorrektnaVersiya, TrialNekorrektnaIn,
} from "@/contracts/trial-nekorrektna";
import { db } from "@/lib/db";
import { bundleDir, readBundle } from "@/lib/trial/bundle";
import { CONFIRMED_SQL } from "@/lib/trial/buyer-gate";
import { trialDir } from "@/lib/trial/config";
import { dorabotkaEff, dorabotkaOn, dorabotkaOstalos, type DorabotkaEff, type DorabotkaReshenie, type DorabotkaRebuildStatus } from "@/lib/trial/dorabotka-limit";
import { editKeyMatches } from "@/lib/trial/edit-key";
import { q, type Tx } from "@/lib/trial/repo-rebuild";
import { iso, jsonOf, rows } from "@/lib/trial/sql";

export type NekorrektnaOut =
  | { ok: true; repeated: boolean; record: NekorrektnaRecord }
  | { ok: false; status: number; error: string };
const no = (status: number, error: string): NekorrektnaOut => ({ ok: false, status, error });

const PAPKA = "nekorrektna";
const PODPIS = ["iskhodnaya", "pervaya", "vtoraya"] as const;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const COLS = sql`id, job_id, ${iso(sql`created_at`)} as created_at, status, note, ${iso(sql`razobrana_at`)} as razobrana_at, vybrano_nomer, snimok`;

type Raw = { id: string; job_id: string; created_at: string; status: NekorrektnaStatus; note: string | null; razobrana_at: string | null;
  vybrano_nomer: number | null; snimok: unknown };
const record = (r: Raw): NekorrektnaRecord => ({ ...r, vybrano_nomer: r.vybrano_nomer as NekorrektnaRecord["vybrano_nomer"],
  snimok: jsonOf<NekorrektnaSnimok>(r.snimok) });

type JobRow = { status: string; edit_key_hash: string | null; bundle_version: number; bundle_hash: string | null; input_path: string | null;
  closed: boolean; past_term: boolean };
type DorRow = { nomer: number; oblasti: unknown; baza_version: number; reshenie: DorabotkaReshenie | null;
  rebuild_status: DorabotkaRebuildStatus | null; rebuild_version: number | null };

const sha = (s: string): string => createHash("sha256").update(s, "utf8").digest("hex");
const nn = (n: number): string => String(n).padStart(2, "0");

async function isDir(p: string): Promise<boolean> {
  return (await fs.lstat(p).catch(() => null))?.isDirectory() === true;
}

async function readText(p: string): Promise<string | null> {
  let h: fs.FileHandle;
  try { h = await fs.open(p, constants.O_RDONLY | constants.O_NOFOLLOW); } catch { return null; }
  try { return (await h.stat()).isFile() ? await h.readFile("utf8") : null; } finally { await h.close(); }
}

async function writeSynced(p: string, data: string): Promise<void> {
  const h = await fs.open(p, constants.O_WRONLY | constants.O_CREAT | constants.O_EXCL | constants.O_NOFOLLOW, 0o640);
  try { await h.writeFile(data, "utf8"); await h.sync(); } finally { await h.close(); }
}

/** Копия папки журнала как есть; симлинки и не-файлы пропускаются (папку пишет воркер, ей не доверяем). */
async function copyTree(src: string, dst: string): Promise<void> {
  await fs.mkdir(dst, { recursive: true });
  for (const e of await fs.readdir(src, { withFileTypes: true })) {
    if (e.isDirectory()) await copyTree(path.join(src, e.name), path.join(dst, e.name));
    else if (e.isFile()) await fs.copyFile(path.join(src, e.name), path.join(dst, e.name), constants.COPYFILE_EXCL);
  }
}

type Plan = { versii: NekorrektnaVersiya[]; texts: Map<number, string>; dorabotki: NekorrektnaDorabotka[]; journals: Map<number, string>;
  nomerOfJob: 0 | 1 | 2 | null; zhurnalNet: boolean };

/** Что войдёт в случай: версии (0 — база 1-й правки, 1/2 — результаты правок), журналы, какую версию человек держал. Только чтение тома. */
async function collect(dir: string, id: string, job: JobRow, all: DorRow[]): Promise<Plan> {
  const root = bundleDir(dir, id)!;
  const journals = new Map<number, string>();
  for (const d of all) {
    const p = path.join(root, "dorabotka", nn(d.nomer));
    if (await isDir(p)) journals.set(d.nomer, p);
  }
  const vers: { version: number; zh: DorRow }[] = [];
  if (all[0]) vers.push({ version: all[0].baza_version, zh: all[0] });
  for (const d of all) {
    const e = dorabotkaEff(d.reshenie, d.rebuild_status);
    if ((e === "gotovo" || e === "prinyato" || e === "vernuto") && d.rebuild_version !== null) vers.push({ version: d.rebuild_version, zh: d });
  }
  const versii: NekorrektnaVersiya[] = [];
  const texts = new Map<number, string>();
  for (const [i, v] of vers.slice(0, 3).entries()) {
    const nomer = i as 0 | 1 | 2;
    let text = await readBundle(dir, id, v.version);
    let istochnik: "bundle" | "zhurnal" = "bundle";
    if (text === null && journals.has(v.zh.nomer)) {   // версию уже стёрла чистка: вектор плана из журнала правки (до — для исходной, после — для результата)
      text = await readText(path.join(journals.get(v.zh.nomer)!, nomer === 0 ? "02-vektor-do.json" : "07-vektor-posle.json"));
      istochnik = "zhurnal";
    }
    if (text !== null) texts.set(nomer, text);
    versii.push({ nomer, podpis: PODPIS[nomer], version: v.version, plan_path: text === null ? null : `${PAPKA}/versiya-${nomer}.json`,
      ...(text !== null && istochnik === "zhurnal" ? { istochnik } : {}) });
  }
  // какая версия сейчас у человека: тот же номер версии тура, иначе те же байты (после «выбрать версию» байты копируются вперёд под новым номером)
  let nomerOfJob: 0 | 1 | 2 | null = null;
  for (const v of versii) if (v.version === job.bundle_version) nomerOfJob = v.nomer;
  if (nomerOfJob === null && job.bundle_hash) for (const v of versii) if (texts.has(v.nomer) && sha(texts.get(v.nomer)!) === job.bundle_hash) nomerOfJob = v.nomer;
  const dorabotki: NekorrektnaDorabotka[] = all.map((d) => ({
    nomer: d.nomer, oblasti: d.oblasti, sostoyanie: dorabotkaEff(d.reshenie, d.rebuild_status), result_version: d.rebuild_version,
    zhurnal_dir: journals.has(d.nomer) ? `${PAPKA}/dorabotka-${d.nomer}` : null,
  }));
  return { versii, texts, dorabotki, journals, nomerOfJob, zhurnalNet: journals.size === 0 };
}

/** Копия случая на том: временная папка → `rename`. Возвращает ничего; любой сбой — исключение (транзакция откатится). */
async function writeCase(dir: string, id: string, p: Plan, snimok: NekorrektnaSnimok): Promise<void> {
  const root = bundleDir(dir, id)!;
  await fs.mkdir(root, { recursive: true });
  const tmp = path.join(root, `.${PAPKA}.${randomBytes(6).toString("hex")}.tmp`);
  await fs.mkdir(tmp, { mode: 0o750 });
  try {
    for (const [n, text] of p.texts) await writeSynced(path.join(tmp, `versiya-${n}.json`), text);
    for (const [n, src] of p.journals) await copyTree(src, path.join(tmp, `dorabotka-${n}`));
    await writeSynced(path.join(tmp, "snimok.json"), JSON.stringify(snimok, null, 2));
    const final = path.join(root, PAPKA);
    await fs.rm(final, { recursive: true, force: true });   // остаток прежней попытки, чья транзакция не дошла до коммита
    await fs.rename(tmp, final);
  } catch (e) {
    await fs.rm(tmp, { recursive: true, force: true }).catch(() => undefined);
    throw e;
  }
}

const jobLocked = (tx: Tx, id: string): Promise<JobRow[]> => q<JobRow>(tx, sql`select j.status, j.edit_key_hash, j.bundle_version, j.bundle_hash,
    j.input_path, ${CONFIRMED_SQL} as closed, coalesce(j.result_expires_at < now(), false) as past_term from trial_jobs j where j.id = ${id} for update`);

async function zapisat(
  jobId: string, requestId: string, k: string | null, dir: string, env: Record<string, string | undefined>,
): Promise<NekorrektnaOut> {
  if (!dorabotkaOn(env)) return no(404, "not_found");
  try {
    return await db().transaction(async (tx): Promise<NekorrektnaOut> => {
      const [job] = await jobLocked(tx, jobId);
      if (!job) return no(404, "not_found");
      if (job.status === "expired" || job.past_term) return no(410, "expired");
      if (k !== null && !editKeyMatches(k, job.edit_key_hash)) return no(403, "forbidden");
      const [had] = await q<Raw>(tx, sql`select ${COLS} from trial_nekorrektnye where job_id = ${jobId}`);
      if (had) return { ok: true, repeated: true, record: record(had) };
      if (job.closed) return no(409, "uzhe_podtverzhdeno");
      const all = await q<DorRow>(tx, sql`select d.nomer, d.oblasti, d.baza_version, d.reshenie, r.status as rebuild_status, r.result_version as rebuild_version
          from trial_dorabotki d left join trial_rebuilds r on r.id = d.rebuild_id where d.job_id = ${jobId} order by d.nomer`);
      const effs: DorabotkaEff[] = all.map((d) => dorabotkaEff(d.reshenie, d.rebuild_status));
      if (effs.some((e) => e === "ochered" || e === "idet")) return no(409, "idet_pravka");
      if (dorabotkaOstalos(effs) > 0) return no(409, "ne_ischerpano");
      const plan = await collect(dir, jobId, job, all);
      const snimok: NekorrektnaSnimok = { versii: plan.versii, dorabotki: plan.dorabotki, foto: { path: job.input_path },
        vybrano_nomer: plan.nomerOfJob, request_id: requestId, ...(plan.zhurnalNet ? { zhurnal: "net" as const } : {}) };
      const [row] = await q<Raw>(tx, sql`insert into trial_nekorrektnye (job_id, vybrano_nomer, snimok)
          values (${jobId}, ${plan.nomerOfJob}, ${JSON.stringify(snimok)}::jsonb) returning ${COLS}`);
      await writeCase(dir, jobId, plan, snimok);
      return { ok: true, repeated: false, record: record(row!) };
    });
  } catch (e) {
    console.error("nekorrektna: запись случая не удалась", e instanceof Error ? e.message : e);
    return no(500, "zapis_ne_udalas");
  }
}

/** Записать случай по заданию (без проверки ключа — для своих вызовов). Повтор по тому же заданию — `repeated: true`, второй записи нет. */
export const sozdat = (jobId: string, requestId: string, dir = trialDir(), env: Record<string, string | undefined> = process.env): Promise<NekorrektnaOut> =>
  zapisat(jobId, requestId, null, dir, env);

/** То же для ручки агента: право — ключ правки `k` из тела (чужой/пустой — 403, как у `dorabotka`). */
export const sozdatAgentu = (jobId: string, inp: TrialNekorrektnaIn, dir = trialDir(), env: Record<string, string | undefined> = process.env): Promise<NekorrektnaOut> =>
  zapisat(jobId, inp.request_id, inp.k, dir, env);

/** Случаи, новые сверху. `cursor` — `id` последней записи прошлой страницы; `limit` 1–200. Чужой вид `cursor` — пустой ответ. */
export async function spisok(o: { status?: NekorrektnaStatus; limit: number; cursor?: string }): Promise<NekorrektnaRecord[]> {
  const limit = Math.min(Math.max(Math.trunc(o.limit) || 1, 1), 200);
  if (o.cursor !== undefined && !UUID.test(o.cursor)) return [];
  const st = o.status ? sql`and status = ${o.status}` : sql``;
  const cur = o.cursor ? sql`and (created_at, id) < (select created_at, id from trial_nekorrektnye where id = ${o.cursor}::uuid)` : sql``;
  const got = await rows<Raw>(sql`select ${COLS} from trial_nekorrektnye where true ${st} ${cur} order by created_at desc, id desc limit ${limit}`);
  return got.map(record);
}

/** Один случай по `id`; нет — null. */
export async function poluchit(id: string): Promise<NekorrektnaRecord | null> {
  if (!UUID.test(id)) return null;
  const [r] = await rows<Raw>(sql`select ${COLS} from trial_nekorrektnye where id = ${id}::uuid`);
  return r ? record(r) : null;
}

/** «Разобрано» с заметкой владельца: `status = 'razobrana'`, `razobrana_at = now()`. Нет случая — null. */
export async function razobrat(id: string, note: string): Promise<NekorrektnaRecord | null> {
  if (!UUID.test(id)) return null;
  const [r] = await rows<Raw>(sql`update trial_nekorrektnye set status = 'razobrana', note = ${note}, razobrana_at = now()
      where id = ${id}::uuid returning ${COLS}`);
  return r ? record(r) : null;
}
