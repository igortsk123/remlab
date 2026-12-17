// «Поправить рамкой» на /try (Z44, план `T-20261217-z44-plan/plan.md` v3 § 6–7, К4): запрос «На доработку» и решение «Принять / Вернуть / Отменить».
// Всё решается под блокировкой строки задания (`for update`), как у `askRebuild`: ключ агента → повтор `request_id` (та же строка, без второй
// работы) → «Подтвердить планировку» нажато (`zakryto`) → задание готово → `baza` = показанная версия (`stale`) → предыдущая идёт или ждёт
// решения (`busy`) → лимит правок (`limit`) → строка очереди `trial_rebuilds` (вид `oblast`) + строка `trial_dorabotki`.
// Права — только у агента со своим ключом `k`; у покупателя ключа нет. После «Подтвердить планировку» (`CONFIRMED_SQL`) — всё закрыто (владелец 54).
//
// Версии. Результат правки публикует воркер (К5) обычной публикацией пересборки: новая `bundle_version`, прежняя файлом цела. «Принять» — версия
// остаётся (строка `prinyato`). «Вернуть» — страница снова показывает ПРЕЖНИЕ данные, но НОВЫМ номером версии (байты базы копируются вперёд:
// номера только растут, страница и `stale` не путаются); возможно, пока результат — текущая версия. «Отменить» — только пока запрос ждёт или идёт:
// строка очереди снимается, версии нет.
//
// Листалка (К4б). Версии плана 0 (исходная) / 1 / 2 (по порядку УДАВШИХСЯ правок) выводит `dorabotka-versii.ts` из строк правок и журнала выбора
// (`trial_dorabotka_vybor`); `versii` — поле статуса. «Выбрать версию» (`delo: "vybrat"`) делает её текущей так же, как «Вернуть»: байты копируются
// вперёд новым номером тура, прежние номера целы, правка не тратится. Байты уходящей версии и базы запроса пишутся в снимки (`versii/v<N>.json`):
// публикация держит лишь две последние `bundle-<N>.json`. «Вернуть» — тот же выбор версии, с которой правили.

import { createHash } from "node:crypto";
import { sql } from "drizzle-orm";
import type { TrialDorabotkaDeloIn, TrialDorabotkaIn, TrialDorabotkaStatus } from "@/contracts/trial-dorabotka";
import { deriveVersii, readVersionBytes, slotOfVersion, writeSnapshot, type EditFact, type VyborFact } from "@/lib/trial/dorabotka-versii";
import { db } from "@/lib/db";
import { randomToken } from "@/lib/token";
import { pruneBundles, readBundle, writeBundle } from "@/lib/trial/bundle";
import { CONFIRMED_SQL } from "@/lib/trial/buyer-gate";
import { trialDir } from "@/lib/trial/config";
import {
  dorabotkaEff, dorabotkaOn, dorabotkaOstalos, dorabotkaPending, dorabotkaStatus, type DorabotkaEff, type DorabotkaRebuildStatus,
  type DorabotkaReshenie,
} from "@/lib/trial/dorabotka-limit";
import { editKeyMatches } from "@/lib/trial/edit-key";
import { KEEP_VERSIONS, pinAfterPublish } from "@/lib/trial/repo-bundle";
import { q, type Tx } from "@/lib/trial/repo-rebuild";
import { rows } from "@/lib/trial/sql";
import { repinCurrentRelease } from "@/lib/trial/tour-bundle";

export type DorabotkaOut =
  | { ok: true; repeated: boolean; nomer: number; dorabotka: TrialDorabotkaStatus }
  | { ok: false; status: number; error: string; version?: number };
const no = (status: number, error: string, version?: number): DorabotkaOut => ({ ok: false, status, error, ...(version !== undefined ? { version } : {}) });

type JobRow = { status: string; edit_key_hash: string | null; bundle_version: number; result_version: number; closed: boolean; past_term: boolean };
type Row = { id: string; nomer: number; request_id: string; baza_version: number; rebuild_id: string | null; reshenie: DorabotkaReshenie | null;
  rebuild_status: DorabotkaRebuildStatus | null; rebuild_version: number | null };

const jobLocked = (tx: Tx, id: string): Promise<JobRow[]> => q<JobRow>(tx, sql`select j.status, j.edit_key_hash, j.bundle_version, j.result_version,
    ${CONFIRMED_SQL} as closed, coalesce(j.result_expires_at < now(), false) as past_term from trial_jobs j where j.id = ${id} for update`);

const rowsOf = (tx: Tx, id: string): Promise<Row[]> => q<Row>(tx, sql`select d.id, d.nomer, d.request_id, d.baza_version, d.rebuild_id, d.reshenie,
    r.status as rebuild_status, r.result_version as rebuild_version from trial_dorabotki d left join trial_rebuilds r on r.id = d.rebuild_id
    where d.job_id = ${id} order by d.nomer`);

type VyborRow = { seq: number; request_id: string; nomer: number; versiya_tura: number; iz_nomer: number | null; iz_versiya: number | null; ruchnaya: boolean };

const vyboryOf = (tx: Tx, id: string): Promise<VyborRow[]> => q<VyborRow>(tx, sql`select seq, request_id, nomer, versiya_tura, iz_nomer, iz_versiya, ruchnaya
    from trial_dorabotka_vybor where job_id = ${id} order by seq`);

const effOf = (r: Row): DorabotkaEff => dorabotkaEff(r.reshenie, r.rebuild_status);
const vyborFact = (v: VyborRow): VyborFact => ({ nomer: v.nomer, versiya: v.versiya_tura, izNomer: v.iz_nomer, izVersiya: v.iz_versiya, ruchnaya: v.ruchnaya });
/** Удавшиеся правки (результат готов и не отменён; публикация тех же байт версии не создаёт) по порядку номеров — не больше двух. */
const factsOf = (all: Row[]): EditFact[] => all.filter((r) => r.reshenie !== "otmeneno" && r.rebuild_status === "done"
  && r.rebuild_version !== null && r.rebuild_version !== r.baza_version).slice(0, 2).map((r) => ({ baza: r.baza_version, result: r.rebuild_version! }));
const statusOf = (all: Row[], version: number, vyb: VyborRow[]): TrialDorabotkaStatus => ({
  ...dorabotkaStatus(all.map(effOf), version), versii: deriveVersii(factsOf(all), vyb.map(vyborFact), version).versii,
});

/** Статус для страницы (`GET edits`): null — «Поправить рамкой» выключено. Только чтение. */
export async function dorabotkaStatusFor(id: string, version: number, env: Record<string, string | undefined> = process.env): Promise<(TrialDorabotkaStatus & { nekorrektna: boolean }) | null> {
  if (!dorabotkaOn(env)) return null;
  const got = await rows<Row>(sql`select d.id, d.nomer, d.request_id, d.baza_version, d.rebuild_id, d.reshenie, r.status as rebuild_status,
      r.result_version as rebuild_version from trial_dorabotki d left join trial_rebuilds r on r.id = d.rebuild_id where d.job_id = ${id} order by d.nomer`);
  const vyb = await rows<VyborRow>(sql`select seq, request_id, nomer, versiya_tura, iz_nomer, iz_versiya, ruchnaya from trial_dorabotka_vybor where job_id = ${id} order by seq`);
  const [nek] = await rows<{ x: number }>(sql`select 1 as x from trial_nekorrektnye where job_id = ${id}`);   // К13: после «Да» страница кнопку не показывает
  return { ...statusOf(got, version, vyb), nekorrektna: nek !== undefined };
}

/** Для воркера (К5): что просили по строке очереди `oblast` — рамки, номер правки (папка журнала) и версия, поверх которой правим. */
export async function dorabotkaOfRebuild(rebuildId: string): Promise<{ jobId: string; nomer: number; oblasti: unknown; baza: number } | null> {
  const [r] = await rows<{ job_id: string; nomer: number; oblasti: unknown; baza_version: number }>(sql`select job_id, nomer, oblasti,
      baza_version from trial_dorabotki where rebuild_id = ${rebuildId}`);
  return r ? { jobId: r.job_id, nomer: r.nomer, oblasti: r.oblasti, baza: r.baza_version } : null;
}

/** «На доработку». 202 — поставлено; повтор того же `request_id` — то же состояние, второй работы нет. */
export async function askDorabotka(id: string, inp: TrialDorabotkaIn, env: Record<string, string | undefined> = process.env, dir = trialDir()): Promise<DorabotkaOut> {
  if (!dorabotkaOn(env)) return no(404, "not_found");
  return db().transaction(async (tx): Promise<DorabotkaOut> => {
    const [job] = await jobLocked(tx, id);
    if (!job) return no(404, "not_found");
    if (job.status === "expired" || job.past_term) return no(410, "expired");
    if (!editKeyMatches(inp.k, job.edit_key_hash)) return no(403, "forbidden");
    const all = await rowsOf(tx, id);
    const vyb = await vyboryOf(tx, id);
    const same = all.find((r) => r.request_id === inp.request_id);
    if (same) return { ok: true, repeated: true, nomer: same.nomer, dorabotka: statusOf(all, job.bundle_version, vyb) };
    if (job.closed) return no(403, "zakryto");
    if (job.status !== "done") return no(409, "not_ready");
    if (job.bundle_version !== inp.baza) return no(409, "stale", job.bundle_version);
    const effs = all.map(effOf);
    const [active] = await q<{ id: string }>(tx, sql`select id from trial_rebuilds where job_id = ${id} and status in ('queued', 'running')`);
    if (active || effs.some(dorabotkaPending)) return no(409, "busy");
    if (dorabotkaOstalos(effs) <= 0) return no(429, "limit");
    const nomer = all.reduce((m, r) => Math.max(m, r.nomer), 0) + 1;
    const rebuildId = randomToken();
    const baseText = await readBundle(dir, id, inp.baza);   // база запроса — версия плана до правки: публикация результата оставит файл лишь на время
    if (baseText !== null) await writeSnapshot(dir, id, inp.baza, baseText);
    await tx.execute(sql`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, kind)
        values (${rebuildId}, ${id}, ${`z44-${inp.request_id}`.slice(0, 64)}, '[]'::jsonb, ${inp.baza}, 'oblast')`);
    await tx.execute(sql`insert into trial_dorabotki (id, job_id, nomer, request_id, oblasti, baza_version, rebuild_id)
        values (${randomToken()}, ${id}, ${nomer}, ${inp.request_id}, ${JSON.stringify(inp.oblasti)}::jsonb, ${inp.baza}, ${rebuildId})`);
    return { ok: true, repeated: false, nomer, dorabotka: statusOf([...all, { id: "", nomer, request_id: inp.request_id, baza_version: inp.baza,
      rebuild_id: rebuildId, reshenie: null, rebuild_status: "queued", rebuild_version: null }], job.bundle_version, vyb) };
  });
}

type Rollback = { version: number; text: string };

/** «Принять / Вернуть / Отменить» по запросу `request_id`. Повтор того же решения — тот же ответ без работы. */
export async function decideDorabotka(
  id: string, inp: TrialDorabotkaDeloIn, dir = trialDir(), pin = repinCurrentRelease, env: Record<string, string | undefined> = process.env,
): Promise<DorabotkaOut> {
  if (!dorabotkaOn(env)) return no(404, "not_found");
  if (inp.delo === "vybrat") return vybratVersiyu(id, inp, dir, pin);
  const back: { v: Rollback | null } = { v: null };
  const out = await db().transaction(async (tx): Promise<DorabotkaOut> => {
    const [job] = await jobLocked(tx, id);
    if (!job) return no(404, "not_found");
    if (job.status === "expired" || job.past_term) return no(410, "expired");
    if (!editKeyMatches(inp.k, job.edit_key_hash)) return no(403, "forbidden");
    const all = await rowsOf(tx, id);
    const vyb = await vyboryOf(tx, id);
    const row = all.find((r) => r.request_id === inp.request_id);
    if (!row) return no(404, "not_found");
    const done = (version = job.bundle_version, more: VyborRow[] = vyb): DorabotkaOut => ({ ok: true, repeated: false, nomer: row.nomer,
      dorabotka: statusOf(all.map((r) => (r === row ? { ...r, reshenie: ({ prinyat: "prinyato", vernut: "vernuto", otmenit: "otmeneno" } as const)[inp.delo] } : r)), version, more) });
    const eff = effOf(row);
    const repeat = { prinyat: "prinyato", vernut: "vernuto", otmenit: "otmeneno" }[inp.delo] === eff;
    if (repeat) return { ok: true, repeated: true, nomer: row.nomer, dorabotka: statusOf(all, job.bundle_version, vyb) };
    if (job.closed) return no(403, "zakryto");
    const mark = (r: DorabotkaReshenie, version: number | null) => tx.execute(sql`update trial_dorabotki set reshenie = ${r}, result_version = ${version},
        decided_at = now() where id = ${row.id}`);
    if (inp.delo === "otmenit") {
      if (eff !== "ochered" && eff !== "idet") return no(409, "stale", job.bundle_version);
      await tx.execute(sql`update trial_rebuilds set status = 'failed', error_code = 'cancelled', finished_at = now(), lease_until = null
          where id = ${row.rebuild_id} and status in ('queued', 'running')`);
      await mark("otmeneno", null);
      return done();
    }
    if (inp.delo === "prinyat") {
      if (eff !== "gotovo") return no(409, "stale", job.bundle_version);
      await mark("prinyato", row.rebuild_version);
      return done();
    }
    // «Вернуть»: результат ещё текущая версия (после него страница уже менялась — возвращать нечего: `stale`)
    if ((eff !== "gotovo" && eff !== "prinyato") || row.rebuild_version === null || job.bundle_version !== row.rebuild_version) {
      return no(409, "stale", job.bundle_version);
    }
    if (row.rebuild_version === row.baza_version) {   // публикация не изменила данные (те же байты): возвращать нечего
      await mark("vernuto", row.rebuild_version);
      return done();
    }
    const text = await readVersionBytes(dir, id, row.baza_version);
    if (text === null) return no(409, "stale", job.bundle_version);
    const next = await switchTo(tx, dir, id, job, all, vyb, slotOfVersion(factsOf(all), vyb.map(vyborFact), row.baza_version) ?? 0, text, `v:${row.request_id}`);
    if (next === null) return no(409, "stale", job.bundle_version);
    await mark("vernuto", next.version);
    back.v = { version: next.version, text };
    return done(next.version, [...vyb, next.row]);
  });
  if (back.v !== null && out.ok) {
    await pruneBundles(dir, id, back.v.version - KEEP_VERSIONS + 1).catch(() => undefined);
    await pinAfterPublish(id, dir, pin);
  }
  return out;
}

/** Общий шаг «Вернуть» и «Выбрать версию»: снимок уходящей версии, байты выбранной — новым номером тура, строка журнала. null — текущих байт нет. */
async function switchTo(tx: Tx, dir: string, id: string, job: JobRow, all: Row[], vyb: VyborRow[], nomer: number, text: string,
  requestId: string): Promise<{ version: number; row: VyborRow } | null> {
  const cur = await readBundle(dir, id, job.bundle_version);
  if (cur === null) return null;
  await writeSnapshot(dir, id, job.bundle_version, cur);
  const d = deriveVersii(factsOf(all), vyb.map(vyborFact), job.bundle_version);
  const from = d.tekushchaya;
  const version = job.result_version + 1;
  await writeBundle(dir, id, version, text);
  await tx.execute(sql`update trial_jobs set result_version = ${version}, bundle_version = ${version},
      bundle_hash = ${createHash("sha256").update(text, "utf8").digest("hex")} where id = ${id}`);
  const row: VyborRow = { seq: vyb.reduce((m, v) => Math.max(m, v.seq), 0) + 1, request_id: requestId.slice(0, 64), nomer, versiya_tura: version,
    iz_nomer: from, iz_versiya: from === null ? null : job.bundle_version, ruchnaya: d.versii.find((v) => v.nomer === nomer)?.ruchnaya === true };
  await tx.execute(sql`insert into trial_dorabotka_vybor (id, job_id, seq, request_id, nomer, versiya_tura, iz_nomer, iz_versiya, ruchnaya)
      values (${randomToken()}, ${id}, ${row.seq}, ${row.request_id}, ${row.nomer}, ${row.versiya_tura}, ${row.iz_nomer}, ${row.iz_versiya}, ${row.ruchnaya})`);
  return { version, row };
}

type VybratIn = Extract<TrialDorabotkaDeloIn, { delo: "vybrat" }>;

/** «Выбрать версию» (листалка): версия плана `nomer_versii` становится текущей новым номером тура. Правка не тратится, счётчик «Осталось» тот же.
 *  Выбор текущей — `repeated` без нового номера; правка рамкой в очереди или идёт — `idet_pravka`; после «Подтвердить планировку» — `uzhe_podtverzhdeno`.
 *  Готовый, но не принятый результат этим выбором принимается (иначе следующий запрос упёрся бы в `busy`). */
async function vybratVersiyu(id: string, inp: VybratIn, dir: string, pin: typeof repinCurrentRelease): Promise<DorabotkaOut> {
  const back: { v: number | null } = { v: null };
  const out = await db().transaction(async (tx): Promise<DorabotkaOut> => {
    const [job] = await jobLocked(tx, id);
    if (!job) return no(404, "not_found");
    if (job.status === "expired" || job.past_term) return no(410, "expired");
    if (!editKeyMatches(inp.k, job.edit_key_hash)) return no(403, "forbidden");
    const all = await rowsOf(tx, id);
    const vyb = await vyboryOf(tx, id);
    const same = vyb.find((v) => v.request_id === inp.request_id);
    if (same) return { ok: true, repeated: true, nomer: same.nomer, dorabotka: statusOf(all, job.bundle_version, vyb) };
    if (job.closed) return no(409, "uzhe_podtverzhdeno");
    if (job.status !== "done") return no(409, "not_ready");
    if (all.some((r) => ["ochered", "idet"].includes(effOf(r)))) return no(409, "idet_pravka");
    const [active] = await q<{ id: string }>(tx, sql`select id from trial_rebuilds where job_id = ${id} and status in ('queued', 'running')`);
    if (active) return no(409, "busy");
    const d = deriveVersii(factsOf(all), vyb.map(vyborFact), job.bundle_version);
    const target = d.versii.find((v) => v.nomer === inp.nomer_versii);
    if (!target) return no(409, "stale", job.bundle_version);
    if (target.nomer === d.tekushchaya) return { ok: true, repeated: true, nomer: target.nomer, dorabotka: statusOf(all, job.bundle_version, vyb) };
    const text = await readVersionBytes(dir, id, target.versiya_tura);
    if (text === null) return no(409, "stale", job.bundle_version);
    const next = await switchTo(tx, dir, id, job, all, vyb, target.nomer, text, inp.request_id);
    if (next === null) return no(409, "not_ready");
    const ready = all.filter((r) => effOf(r) === "gotovo");
    for (const r of ready) {
      await tx.execute(sql`update trial_dorabotki set reshenie = 'prinyato', result_version = ${r.rebuild_version}, decided_at = now() where id = ${r.id}`);
    }
    back.v = next.version;
    return { ok: true, repeated: false, nomer: target.nomer,
      dorabotka: statusOf(all.map((r) => (ready.includes(r) ? { ...r, reshenie: "prinyato" as const } : r)), next.version, [...vyb, next.row]) };
  });
  if (back.v !== null && out.ok) {
    await pruneBundles(dir, id, back.v - KEEP_VERSIONS + 1).catch(() => undefined);
    await pinAfterPublish(id, dir, pin);
  }
  return out;
}
