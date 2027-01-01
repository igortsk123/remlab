import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z4206 (план Астры №1057, «Связь с конвейером», автозамена снятого товара): при одновременной правке риелтора система не затирает его изменения,
// устаревшая замена пересматривается. НАСТОЯЩАЯ пустая Postgres (TEST_DATABASE_URL), гоняется только при ней.
//
// ЧТО ЗДЕСЬ «ЗАМЕНА». Кода замены (запрос 1054, итог 1056 от №5) в main ещё нет, поэтому замена проверяется тем, как она опубликуется: как пересборка тура
// вида `edit` через ту же очередь и ту же публикацию (`claimRebuild` → `publishRebuild`), что и любая правка риелтора, с причиной `cause: "replacement"`.
// Защита от затирания — в этой публикации: версия страницы, от которой считалась замена (`base_version`), сверяется в транзакции публикации (иначе `stale`, ничего не пишем),
// а правки риелтора, подтверждённые после постановки замены, остаются `built = false` и уходят в СЛЕДУЮЩУЮ версию. Когда появятся 1054/1056, этот файл дополнить проходом через них.
// ЧЕГО ЗДЕСЬ НЕТ: настоящей параллельной гонки двух публикаций (замок строки `for update` тестом не доказан — сценарии идут последовательно; смену страницы «из-под» замены
// изображает прямая запись версии, как у повторной выдачи/доработки, а не вторая активная пересборка — её не даёт индекс `trial_rebuilds_active_uq`), правки, привязанной к этой
// пересборке (`rebuild_id`) уже после взятия воркером (открытый вопрос ведущему), постановки замены (1054) и её расхода.
// Журнал пакета партнёра (`partner_limit_ledger`) публикацией замены не меняется — правило списания TG 2000; проверяется только публикация, постановка замены пока не написана.
// Чужие ждущие пересборки общей пробной базы перед взятием гасятся (`failed`/`internal`), чтобы воркер взял нашу: файлы пробы идут по одному под общим замком.

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `replacement-revision-${process.pid}`);
const sha = (s: string) => createHash("sha256").update(s, "utf8").digest("hex");
const bundle = (id: string, rev: number) => JSON.stringify({ trial: { job_id: id }, rev });
const PIN = async (): Promise<"exists"> => "exists";
const CAUSE = "replacement";

let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let tok: typeof import("@/lib/token");
let W: typeof import("@/lib/trial/repo-rebuild-worker");
let bundles: typeof import("@/lib/trial/bundle");
let seq = 0;
const saved: Record<string, string | undefined> = {};

/** `edits` — названия комнат, которые воркер получил при взятии (что вошло в сборку). */
type Lease = { id: string; attempt: number; leaseToken: string; jobId: string; baseVersion: number; edits: string[] };

/** Готовый тур: задание `done`, версия 1; с партнёром — ещё и запись в журнале пакета (+10, резерв −1, списание 0), как у принятой планировки. */
async function tour(withPartner = false): Promise<{ id: string; partner: string | null }> {
  const id = tok.randomToken();
  let partner: string | null = null;
  if (withPartner) {
    partner = `z4206-${Date.now().toString(36)}${++seq}`;
    await pg`insert into partners (id, name, mode) values (${partner}, ${"Партнёр " + partner}, 'test')`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${partner}, 'test', 10)`;
  }
  await pg`insert into trial_jobs (id, status, stage, input_mime, input_bytes, edit_key_hash, bundle_version, result_version, bundle_hash, partner_id)
    values (${id}, 'done', 'done', 'image/png', 100, ${sha(id)}, 1, 1, ${sha(bundle(id, 1))}, ${partner})`;
  await bundles.writeBundle(DIR, id, 1, bundle(id, 1));
  if (partner) {
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${partner}, 'reserve', -1, ${id})`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${partner}, 'charge', 0, ${id})`;
  }
  return { id, partner };
}
/** Замену ставят в очередь кнопкой «с версии base» (вид `edit`), воркер берёт её и считает. */
async function queueReplacement(id: string, base = 1): Promise<Lease> {
  const rb = tok.randomToken();
  await pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, kind) values (${rb}, ${id}, ${"req-" + rb.slice(0, 12)}, '[]'::jsonb, ${base}, 'edit')`;
  // чужие ждущие пересборки общей пробной базы воркеру не отдаём — он берёт только нашу
  await pg`update trial_rebuilds set status = 'failed', error_code = 'internal', finished_at = now()
    where job_id <> ${id} and (status = 'queued' or (status = 'running' and lease_until < now()))`;
  const g = await W.claimRebuild(`w-${rb.slice(0, 6)}`, { edit: true }, DIR);
  expect(g, "воркер должен взять поставленную замену").not.toBeNull();
  expect(g!.jobId).toBe(id);
  return { id: g!.id, attempt: g!.attempt, leaseToken: g!.leaseToken, jobId: id, baseVersion: g!.baseVersion, edits: (g!.edits ?? []).map((e) => e.name) };
}
const publish = (l: Lease, rev: number) => {
  const text = bundle(l.jobId, rev);
  return W.publishRebuild({ id: l.id, attempt: l.attempt, leaseToken: l.leaseToken, jobId: l.jobId, cause: CAUSE }, text, sha(text), DIR, PIN);
};
const jobRow = async (id: string) => (await pg`select status, bundle_version, result_version, bundle_hash from trial_jobs where id = ${id}`)[0]!;
const rebuildRow = async (rb: string) => (await pg`select status, error_code, result_version from trial_rebuilds where id = ${rb}`)[0]!;
/** Правка риелтора (комната): `confirmed` — подтверждена; черновик в сборку не идёт. */
async function realtorEdit(id: string, room: string, name: string, confirmed = true): Promise<void> {
  await pg`insert into trial_room_edits (job_id, room_key, panel, src_id, anchor, name, kind, w_cm, d_cm, request_id, confirmed_at)
    values (${id}, ${room}, 'p1', ${room}, ${'{"x":0.5,"y":0.5}'}::jsonb, ${name}, 'living', 400, 300, ${"req-" + room + seq++}, case when ${confirmed} then now() else null end)`;
}
const editsOf = async (id: string) => pg`select room_key, name, w_cm, d_cm, built from trial_room_edits where job_id = ${id} order by room_key`;
const ledgerOf = async (partner: string) => pg`select kind, qty, job_id from partner_limit_ledger where partner_id = ${partner} order by id`;
/** Чужая публикация (правка риелтора или другая пересборка) успела сменить страницу: версия растёт, как у `publishRebuild`. */
async function someoneElsePublished(id: string, rev: number): Promise<number> {
  const j = await jobRow(id);
  const next = (j.result_version as number) + 1;
  const text = bundle(id, rev);
  await bundles.writeBundle(DIR, id, next, text);
  await pg`update trial_jobs set result_version = ${next}, bundle_version = ${next}, bundle_hash = ${sha(text)} where id = ${id}`;
  return next;
}

describe.skipIf(!URL)("замена товара и одновременная правка риелтора: версии и правки (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    // с включённым партнёрским API воркер «try» не берёт партнёрские задания (`laneFilter`): тест сам решает, что включено
    for (const k of ["PARTNER_API", "TRY_LOGIN"] as const) { saved[k] = process.env[k]; delete process.env[k]; }
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) {
        await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
      }
    });
    await fs.mkdir(DIR, { recursive: true });
    tok = await import("@/lib/token");
    W = await import("@/lib/trial/repo-rebuild-worker");
    bundles = await import("@/lib/trial/bundle");
  }, TRIAL_DB_LOCK_WAIT_MS);

  afterAll(async () => {
    await pg?.end();
    await dbLock?.release();
    await fs.rm(DIR, { recursive: true, force: true });
    delete process.env.DATABASE_URL;
    delete process.env.TRIAL_DIR;
    for (const [k, v] of Object.entries(saved)) { if (v === undefined) delete process.env[k]; else process.env[k] = v; }
  });

  it("замена без чужих правок: одна новая версия, причина записана, строка очереди done", async () => {
    const { id } = await tour();
    const l = await queueReplacement(id);
    expect(l.baseVersion).toBe(1);
    expect(await publish(l, 2)).toMatchObject({ version: 2, repeated: false });
    expect(await jobRow(id)).toMatchObject({ bundle_version: 2, result_version: 2, bundle_hash: sha(bundle(id, 2)) });
    expect(await rebuildRow(l.id)).toMatchObject({ status: "done", result_version: 2 });
    expect((await pg`select progress from trial_rebuilds where id = ${l.id}`)[0]!.progress).toMatchObject({ cause: CAUSE });
    expect(await bundles.readBundle(DIR, id, 2)).toBe(bundle(id, 2));
    expect(await bundles.readBundle(DIR, id, 3)).toBeNull();
  });

  it("риелтор поправил комнату, пока шла замена: его правка не затёрта и не помечена собранной — уйдёт в следующую версию; прежняя (до замены) собрана", async () => {
    const { id } = await tour();
    await realtorEdit(id, "kitchen-1", "Кухня-гостиная");                 // подтверждена ДО постановки замены — вошла в неё
    await new Promise((r) => setTimeout(r, 20));
    const l = await queueReplacement(id);
    await new Promise((r) => setTimeout(r, 20));
    await realtorEdit(id, "bedroom-1", "Спальня родителей");             // подтверждена ПОСЛЕ — пришла во время сборки
    await realtorEdit(id, "living", "Гостиная (черновик)", false);        // черновик в сборку не идёт
    expect(l.edits, "в сборку замены вошла правка, подтверждённая до постановки, и не вошли пришедшая позже и черновик").toEqual(["Кухня-гостиная"]);
    expect(await publish(l, 2)).toMatchObject({ version: 2, repeated: false });
    expect(await editsOf(id)).toEqual([
      { room_key: "bedroom-1", name: "Спальня родителей", w_cm: 400, d_cm: 300, built: false },
      { room_key: "kitchen-1", name: "Кухня-гостиная", w_cm: 400, d_cm: 300, built: true },
      { room_key: "living", name: "Гостиная (черновик)", w_cm: 400, d_cm: 300, built: false },
    ]);
  });

  it("страница успела смениться под заменой: публикации нет, версия и байты чужой версии целы, замена failed «stale», правки не тронуты", async () => {
    const { id } = await tour();
    const l = await queueReplacement(id);                                  // считает от версии 1
    await realtorEdit(id, "living", "Гостиная с лоджией");
    // страницу сменил другой путь записи версии (повторная выдача, доработка рамкой): вторая активная пересборка на одно задание невозможна (`trial_rebuilds_active_uq`)
    const theirs = await someoneElsePublished(id, 2);
    expect(theirs).toBe(2);
    expect(await publish(l, 3)).toBe("stale");
    expect(await jobRow(id)).toMatchObject({ bundle_version: 2, result_version: 2, bundle_hash: sha(bundle(id, 2)) });
    expect(await bundles.readBundle(DIR, id, 2)).toBe(bundle(id, 2));      // чужая версия не перезаписана
    expect(await bundles.readBundle(DIR, id, 3)).toBeNull();               // третьей версии от замены нет
    expect(await rebuildRow(l.id)).toMatchObject({ status: "failed", error_code: "stale" });
    expect(await editsOf(id)).toEqual([{ room_key: "living", name: "Гостиная с лоджией", w_cm: 400, d_cm: 300, built: false }]);
    expect(await publish(l, 3)).toBe("lease_lost");                        // повтор устаревшей публикации тоже ничего не пишет
    expect((await jobRow(id)).bundle_version).toBe(2);
  });

  it("устаревшая замена пересматривается: после stale новая замена встаёт (активной нет), считает от ТЕКУЩЕЙ версии и публикует третью, ничего не потеряв", async () => {
    const { id } = await tour();
    const old = await queueReplacement(id);
    // пока замена идёт, вторую активную на это же задание база не пускает
    await expect(pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, kind) values (${tok.randomToken()}, ${id}, 'req-dubl-0001', '[]'::jsonb, 1, 'edit')`).rejects.toThrow();
    await realtorEdit(id, "living", "Гостиная с лоджией");
    await someoneElsePublished(id, 2);
    expect(await publish(old, 3)).toBe("stale");
    // кнопку нажали на старой странице (база 1), но воркер берёт ТЕКУЩУЮ версию страницы, а не ту, с которой нажали
    await new Promise((r) => setTimeout(r, 20));
    const again = await queueReplacement(id, 1);
    expect(again.id).not.toBe(old.id);
    expect(again.baseVersion).toBe(2);
    expect(again.edits, "пересмотренная замена получила правку риелтора, на которой прошлая устарела").toEqual(["Гостиная с лоджией"]);
    expect(await publish(again, 3)).toMatchObject({ version: 3, repeated: false });
    expect(await editsOf(id)).toEqual([{ room_key: "living", name: "Гостиная с лоджией", w_cm: 400, d_cm: 300, built: true }]);   // теперь правка вошла в версию
    expect(await jobRow(id)).toMatchObject({ bundle_version: 3, result_version: 3 });
    expect(await rebuildRow(again.id)).toMatchObject({ status: "done", result_version: 3 });
    expect(await bundles.readBundle(DIR, id, 2)).toBe(bundle(id, 2));
    expect(await bundles.readBundle(DIR, id, 3)).toBe(bundle(id, 3));
  });

  it("повтор публикации той же замены (ответ потерялся): та же версия, вторая не появляется", async () => {
    const { id } = await tour();
    const l = await queueReplacement(id);
    expect(await publish(l, 2)).toMatchObject({ version: 2, repeated: false });
    expect(await publish(l, 2)).toMatchObject({ version: 2, repeated: true });
    expect(await publish(l, 9), "то же право на публикацию, но другое тело — не повтор, второй версии нет").toBe("lease_lost");
    expect(await jobRow(id)).toMatchObject({ bundle_version: 2, result_version: 2 });
    expect(await bundles.readBundle(DIR, id, 3)).toBeNull();
  });

  it("публикация замены бесплатная: журнал пакета партнёра до и после не меняется — ни при успешной, ни при устаревшей замене (расход при постановке — с 1054)", async () => {
    const { id, partner } = await tour(true);
    const before = await ledgerOf(partner!);
    expect(before.map((r) => r.kind)).toEqual(["test", "reserve", "charge"]);
    const ok = await queueReplacement(id);
    expect(await publish(ok, 2)).toMatchObject({ version: 2 });
    expect(await ledgerOf(partner!)).toEqual(before);
    const stale = await queueReplacement(id);
    await someoneElsePublished(id, 3);
    expect(await publish(stale, 4)).toBe("stale");
    expect(await ledgerOf(partner!)).toEqual(before);
  });
});
