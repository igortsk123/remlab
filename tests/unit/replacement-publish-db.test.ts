import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { bundleOf } from "./_trial-bundle-db";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z4207 (план Астры №1058, «Связь с конвейером», автозамена снятого товара): новая версия публикуется после успешной проверки; прежняя ссылка сохранена,
// фотографии соответствуют новой сцене, при сбое остаётся рабочая версия. НАСТОЯЩАЯ пустая Postgres (TEST_DATABASE_URL), гоняется только при ней.
//
// ЧТО ЗДЕСЬ «ЗАМЕНА». Кода замены (запрос 1054, итог 1056 от №5) в main ещё нет (есть только контракт `contracts/product-replacement.ts`), поэтому, как в Z4206, замена
// проверяется тем, как она опубликуется: пересборка вида `edit` с отметкой «подтверждена» (`progress.confirm`, как у «Подтвердить планировку») через ту же очередь и ту же
// публикацию (`claimRebuild` → `publishRebuild`, причина `cause: "replacement"`). «Проверка» — это решение воркера: собрал и сообщил `publishRebuild`, либо не прошла
// и он сообщил сбой `failRebuild` (коды `internal`, `no_match`, `regress` — неповторяемые). Когда появятся 1054/1056, файл дополнить проходом через них.
// «Ссылка» — то, по чему покупатель открывает тур: задание (`trial_jobs.id`), ключ правок и закреплённая за заданием страница-витрина (файл `release`); публикация их не меняет,
// а закрепление витрины после публикации (`pin`) подменено записью вызова: настоящая витрина (`DEMO_DIR`) в этом тесте не нужна.
// «Фотографии» — партия автофото той же транзакции публикации (`trial_photo_batches` / `trial_photo_tasks`): версия сцены и подпись расстановки комнаты.
// ЧЕГО ЗДЕСЬ НЕТ: самой постановки замены и проверки размещения (№5), настоящего снимка кадров (сервис кадров не вызывается), постановки фото при сбое самой транзакции
// (сбой базы изображается сбоем закрепления витрины и сбоем воркера), открытия страницы тура по HTTP. Журнал пакета партнёра публикацией не меняется — правило TG 2000.
// Чужие ждущие пересборки общей пробной базы перед взятием гасятся (`failed`/`internal`): файлы пробы идут по одному под общим замком.

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `replacement-publish-${process.pid}`);
const sha = (s: string) => createHash("sha256").update(s, "utf8").digest("hex");
const CAUSE = "replacement";
const RELEASE1 = "a1".repeat(16);      // закреплённая за заданием страница до замены (32 знака, как хэш витрины)

// Сцена тура: гостиная + две спальни (видны фото), мебель и ракурсы есть; `sofa` — товар в гостиной (его и заменяют).
const geo = { w: 400, d: 300, title: "Комната", openings: [], radiators: [] };
const cams = (x: number) => [{ name: "C1", x, y: 20, rot: 136, fov: 90, pose: 3, pshift: 0.005 }, { name: "C2", x: x + 100, y: 200, rot: -40, fov: 84, pose: 3 }];
const item = (role: string, msid: string, x: number) => ({ role, x, y: 50, rot: 0, w: 200, d: 90, h: 80, sku: { msid, sid: msid } });
const ROOMS = [["living", "living", 20], ["bedroom-1", "bedroom", 12], ["bedroom-2", "bedroom", 15]] as const;
const scene = (id: string, sofa: string): string => JSON.stringify(bundleOf(id, {
  rooms_geo: Object.fromEntries(ROOMS.map(([r]) => [r, geo])),
  apartment_rooms: ROOMS.map(([r, kind]) => ({ id: r, kind, furniture_state: "ready", photo_ok: true })),
  variants: ROOMS.map(([r]) => ({ id: `${r}-scandi`, room_id: r, style: "scandi", style_id: "scandi", title: "scandi", cams: cams(10), room_size: { w: 400, d: 300 },
    items: [item("диван", r === "living" ? sofa : `1_${r}`, 100), item("стол", `2_${r}`, 300)], decor: [] })),
  trial: { job_id: id, panels: [{ id: "p0", title: "", rooms: ROOMS.map(([r, k, a], i) => ({ id: r, src_id: `s-${r}`, name: r, kind: k, areaM2: a, bbox: { x: i * 400, y: 0, w: 400, d: 300 }, contour: [], flags: [] })), openings: [] }] },
}));
const OLD_SOFA = "1_divan-vanya", NEW_SOFA = "7_divan-lars";
const PIN_OK = async (): Promise<"exists"> => "exists";

let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let tok: typeof import("@/lib/token");
let W: typeof import("@/lib/trial/repo-rebuild-worker");
let bundles: typeof import("@/lib/trial/bundle");
let files: typeof import("@/lib/trial/tour-files");
let tourBundle: typeof import("@/lib/trial/tour-bundle");
let seq = 0;
const made: string[] = [];
const saved: Record<string, string | undefined> = {};

type Lease = { id: string; attempt: number; leaseToken: string; jobId: string; baseVersion: number };

/** Готовый тур: задание `done`, версия 1 (сцена со старым диваном), страница закреплена за заданием; с партнёром — ещё и запись в журнале пакета (+10, резерв −1, списание 0). */
async function tour(withPartner = false): Promise<{ id: string; partner: string | null; editKey: string }> {
  const id = tok.randomToken();
  made.push(id);
  let partner: string | null = null;
  if (withPartner) {
    partner = `z4207-${Date.now().toString(36)}${++seq}`;
    await pg`insert into partners (id, name, mode) values (${partner}, ${"Партнёр " + partner}, 'test')`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${partner}, 'test', 10)`;
  }
  const editKey = sha("key-" + id);
  const v1 = scene(id, OLD_SOFA);
  await pg`insert into trial_jobs (id, status, stage, input_mime, input_bytes, edit_key_hash, bundle_version, result_version, bundle_hash, partner_id)
    values (${id}, 'done', 'done', 'image/png', 100, ${editKey}, 1, 1, ${sha(v1)}, ${partner})`;
  await bundles.writeBundle(DIR, id, 1, v1);
  await tourBundle.pinJobRelease(id, RELEASE1, DIR);
  if (partner) {
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${partner}, 'reserve', -1, ${id})`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${partner}, 'charge', 0, ${id})`;
  }
  return { id, partner, editKey };
}
/** Поставить в очередь подтверждённую пересборку `edit` и взять её воркером. */
async function queue(id: string, base: number): Promise<Lease> {
  const rb = tok.randomToken();
  await pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, kind, progress) values (${rb}, ${id}, ${"req-" + rb.slice(0, 12)}, '[]'::jsonb, ${base}, 'edit', '{"confirm": true}'::jsonb)`;
  await pg`update trial_rebuilds set status = 'failed', error_code = 'internal', finished_at = now()
    where job_id <> ${id} and (status = 'queued' or (status = 'running' and lease_until < now()))`;
  const g = await W.claimRebuild(`w-${rb.slice(0, 6)}`, { edit: true }, DIR);
  expect(g, "воркер должен взять поставленную пересборку").not.toBeNull();
  expect(g!.jobId).toBe(id);
  return { id: g!.id, attempt: g!.attempt, leaseToken: g!.leaseToken, jobId: id, baseVersion: g!.baseVersion };
}
type PinCall = { jobId: string; versionAtCall: number };
/** Закрепление витрины подменено: записывает, какую версию видело в момент вызова (после фиксации публикации). */
const recordingPin = (calls: PinCall[], fail = false) => async (jobId: string): Promise<"exists"> => {
  calls.push({ jobId, versionAtCall: ((await pg`select bundle_version from trial_jobs where id = ${jobId}`)[0]!.bundle_version as number) });
  if (fail) throw new Error("закрепить витрину не удалось");
  return "exists";
};
const publish = (l: Lease, text: string, pin: (id: string, dir?: string) => Promise<"pinned" | "exists"> = PIN_OK) =>
  W.publishRebuild({ id: l.id, attempt: l.attempt, leaseToken: l.leaseToken, jobId: l.jobId, cause: CAUSE }, text, sha(text), DIR, pin);
const fail = (l: Lease, code: "internal" | "no_match" | "regress" | "pipeline_error" = "no_match", retryable = false) =>
  W.failRebuild({ id: l.id, attempt: l.attempt, leaseToken: l.leaseToken, code, retryable, spentUsd: 0 } as Parameters<typeof W.failRebuild>[0]);
const jobRow = async (id: string) => (await pg`select id, status, bundle_version, result_version, bundle_hash, edit_key_hash, partner_id from trial_jobs where id = ${id}`)[0]!;
const rebuildRow = async (rb: string) => (await pg`select status, error_code, result_version from trial_rebuilds where id = ${rb}`)[0]!;
const ledgerOf = async (partner: string) => pg`select kind, qty, job_id from partner_limit_ledger where partner_id = ${partner} order by id`;
const batches = (id: string) => pg`select id, rebuild_id, bundle_version, status, tasks from trial_photo_batches where job_id = ${id} order by created_at, id`;
const tasks = (id: string) => pg`select id, batch_id, room_id, variant_id, status, variant_sig from trial_photo_tasks where job_id = ${id} order by created_at, ord`;
/** Первая подтверждённая планировка (v1 → v2): воркер снял фото по трём комнатам со старым диваном; возвращает задания по комнатам. */
async function confirmedFirst(id: string): Promise<void> {
  const l = await queue(id, 1);
  expect(await publish(l, scene(id, OLD_SOFA) + " ")).toMatchObject({ version: 2, repeated: false });
}

describe.skipIf(!URL)("публикация замены товара: версия, ссылка, фотографии, сбой (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    // без партнёрского API и режима Этажей: воркер «try» берёт и партнёрские задания, автофото ставит по старому правилу
    for (const k of ["PARTNER_API", "TRY_LOGIN", "TRIAL_READER"] as const) { saved[k] = process.env[k]; delete process.env[k]; }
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
    files = await import("@/lib/trial/tour-files");
    tourBundle = await import("@/lib/trial/tour-bundle");
  }, TRIAL_DB_LOCK_WAIT_MS);

  afterAll(async () => {
    // фото-задачи этого файла не должны занять суточный потолок автофото соседним файлам
    if (made.length) {
      await pg`delete from trial_photo_tasks where job_id in ${pg(made)}`.catch(() => undefined);
      await pg`delete from trial_photo_batches where job_id in ${pg(made)}`.catch(() => undefined);
    }
    await pg?.end();
    await dbLock?.release();
    await fs.rm(DIR, { recursive: true, force: true });
    delete process.env.DATABASE_URL;
    delete process.env.TRIAL_DIR;
    for (const [k, v] of Object.entries(saved)) { if (v === undefined) delete process.env[k]; else process.env[k] = v; }
  });

  it("успешная замена: одна новая версия с новым диваном, прежняя версия цела, закрепление витрины — после фиксации, строка очереди done", async () => {
    const { id } = await tour();
    const l = await queue(id, 1);
    expect(l.baseVersion).toBe(1);
    const calls: PinCall[] = [];
    const v2 = scene(id, NEW_SOFA);
    expect(await publish(l, v2, recordingPin(calls))).toMatchObject({ version: 2, repeated: false, release: "exists" });
    expect(await jobRow(id)).toMatchObject({ status: "done", bundle_version: 2, result_version: 2, bundle_hash: sha(v2) });
    expect(await rebuildRow(l.id)).toMatchObject({ status: "done", result_version: 2 });
    expect((await pg`select progress from trial_rebuilds where id = ${l.id}`)[0]!.progress).toMatchObject({ cause: CAUSE });
    expect(await bundles.readBundle(DIR, id, 2)).toBe(v2);
    expect(await bundles.readBundle(DIR, id, 1), "прежняя версия цела: её открывают те, у кого страница ещё на ней").toBe(scene(id, OLD_SOFA));
    expect(calls, "витрину закрепляют ровно один раз и уже после того, как версия 2 зафиксирована").toEqual([{ jobId: id, versionAtCall: 2 }]);
  });

  it("прежняя ссылка сохранена: то же задание, тот же ключ правок, та же партнёрская принадлежность, закреплённая страница не подменена", async () => {
    const { id, partner, editKey } = await tour(true);
    const before = await jobRow(id);
    expect(await files.jobRelease(DIR, id)).toBe(RELEASE1);
    const l = await queue(id, 1);
    expect(await publish(l, scene(id, NEW_SOFA))).toMatchObject({ version: 2 });
    expect(await jobRow(id)).toMatchObject({ id, edit_key_hash: editKey, partner_id: partner, status: "done", result_version: 2 });
    expect((await jobRow(id)).id).toBe(before.id);
    expect(await files.jobRelease(DIR, id), "публикация сама витрину не меняет — это делает закрепление после неё").toBe(RELEASE1);
    expect((await pg`select count(*)::int as n from trial_jobs where id = ${id}`)[0]!.n).toBe(1);
  });

  it("фотографии соответствуют новой сцене: партия привязана к версии и к этой замене, снимается только комната с новым диваном, остальные не пересъёмка", async () => {
    const { id } = await tour();
    await confirmedFirst(id);                                          // версия 2: фото по трём комнатам со старым диваном
    const first = await batches(id);
    expect(first).toHaveLength(1);
    expect(first[0]).toMatchObject({ bundle_version: 2, status: "queued", tasks: 3 });
    const oldTasks = await tasks(id);
    expect(oldTasks.map((t) => t.room_id).sort()).toEqual(["bedroom-1", "bedroom-2", "living"]);
    const oldLiving = oldTasks.find((t) => t.room_id === "living")!;
    const l = await queue(id, 2);
    const v3 = scene(id, NEW_SOFA);
    expect(await publish(l, v3)).toMatchObject({ version: 3, repeated: false });
    const all = await batches(id);
    expect(all).toHaveLength(2);
    expect(all[1]).toMatchObject({ rebuild_id: l.id, bundle_version: 3, status: "queued", tasks: 1 });
    const now = await tasks(id);
    expect(now, "новая задача одна — гостиная; спальни со своими прежними задачами").toHaveLength(4);
    const fresh = now.filter((t) => t.batch_id === all[1]!.id);
    expect(fresh.map((t) => t.room_id)).toEqual(["living"]);
    expect(fresh[0]!.variant_sig, "подпись расстановки новая: диван другой").not.toBe(oldLiving.variant_sig);
    for (const r of ["bedroom-1", "bedroom-2"]) {
      expect(now.filter((t) => t.room_id === r).map((t) => t.batch_id)).toEqual([first[0]!.id]);
    }
    expect(JSON.parse((await bundles.readBundle(DIR, id, 3))!).variants.find((v: { room_id: string }) => v.room_id === "living").items[0].sku.msid).toBe(NEW_SOFA);
  });

  it("замена без изменения сцены (тот же товар) новых фото не ставит; повтор той же публикации — та же версия и та же партия", async () => {
    const { id } = await tour();
    await confirmedFirst(id);
    const l = await queue(id, 2);
    const same = scene(id, OLD_SOFA) + "  ";                           // байты иные, чем у версии 2 (там один пробел), сцена та же
    expect(await publish(l, same)).toMatchObject({ version: 3, repeated: false });
    const after = await batches(id);
    expect(after.map((b) => [b.bundle_version, b.tasks])).toEqual([[2, 3], [3, 0]]);
    expect(await publish(l, same)).toMatchObject({ version: 3, repeated: true });
    expect((await batches(id)).length, "повтор публикации второй партии не ставит").toBe(2);
    expect(await tasks(id)).toHaveLength(3);
  });

  it("проверка не прошла (воркер сообщил неповторяемый сбой): новой версии нет, рабочая версия и ссылка целы, фото не поставлены, замена failed", async () => {
    const { id, editKey } = await tour();
    await confirmedFirst(id);                                          // версия 2 — рабочая
    const batchesBefore = await batches(id), tasksBefore = await tasks(id);
    const working = await jobRow(id);
    const l = await queue(id, 2);
    expect(await fail(l, "no_match")).toBe("failed");
    expect(await rebuildRow(l.id)).toMatchObject({ status: "failed", error_code: "no_match" });
    expect(await jobRow(id)).toEqual(working);
    expect(await jobRow(id)).toMatchObject({ bundle_version: 2, edit_key_hash: editKey });
    expect(await bundles.readBundle(DIR, id, 3), "третьей версии от неудавшейся замены нет").toBeNull();
    expect(await bundles.readBundle(DIR, id, 2)).not.toBeNull();
    expect(await files.jobRelease(DIR, id)).toBe(RELEASE1);
    expect(await batches(id)).toEqual(batchesBefore);
    expect(await tasks(id)).toEqual(tasksBefore);
    expect(await publish(l, scene(id, NEW_SOFA)), "поздняя публикация уже закрытой замены ничего не пишет").toBe("lease_lost");
    expect((await jobRow(id)).bundle_version).toBe(2);
    const again = await queue(id, 2);                                   // после сбоя замену можно повторить — и она публикуется
    expect(await publish(again, scene(id, NEW_SOFA))).toMatchObject({ version: 3, repeated: false });
  });

  it("повторяемый сбой возвращает замену в очередь, версия не меняется", async () => {
    const { id } = await tour();
    const l = await queue(id, 1);
    expect(await fail(l, "internal", true)).toBe("queued");
    expect(await rebuildRow(l.id)).toMatchObject({ status: "queued" });
    expect(await jobRow(id)).toMatchObject({ bundle_version: 1, result_version: 1, bundle_hash: sha(scene(id, OLD_SOFA)) });
    expect(await bundles.readBundle(DIR, id, 2)).toBeNull();
  });

  it("сбой закрепления витрины после публикации: версия 2 остаётся опубликованной, замена done, прежняя страница закреплена, ошибка не уходит наружу", async () => {
    const { id } = await tour();
    const l = await queue(id, 1);
    const calls: PinCall[] = [];
    const v2 = scene(id, NEW_SOFA);
    const out = await publish(l, v2, recordingPin(calls, true));
    expect(out).toMatchObject({ version: 2, repeated: false, release: "failed" });
    expect(calls).toEqual([{ jobId: id, versionAtCall: 2 }]);
    expect(await jobRow(id)).toMatchObject({ status: "done", bundle_version: 2, bundle_hash: sha(v2) });
    expect(await rebuildRow(l.id)).toMatchObject({ status: "done", result_version: 2 });
    expect(await bundles.readBundle(DIR, id, 2)).toBe(v2);
    expect(await files.jobRelease(DIR, id), "закрепление не удалось — страница осталась прежней, рабочей").toBe(RELEASE1);
  });

  it("первая публикация с теми же байтами, что у текущей версии: версия не растёт (повтор), новой версии, файла и фотографий нет, страница закрепляется как обычно", async () => {
    const { id } = await tour();
    await confirmedFirst(id);                                          // версия 2 = сцена со старым диваном + пробел
    const v2 = scene(id, OLD_SOFA) + " ";
    const tasksBefore = await tasks(id);
    const l = await queue(id, 2);
    const calls: PinCall[] = [];
    expect(await publish(l, v2, recordingPin(calls))).toMatchObject({ version: 2, repeated: true, release: "exists" });   // тот же хэш, что у версии 2, — это ПЕРВАЯ публикация этой замены, не повтор закрытой
    expect(await jobRow(id)).toMatchObject({ status: "done", bundle_version: 2, result_version: 2, bundle_hash: sha(v2) });
    expect(await rebuildRow(l.id)).toMatchObject({ status: "done", result_version: 2 });
    expect(await bundles.readBundle(DIR, id, 3), "третьей версии нет: сцена не менялась").toBeNull();
    expect(await bundles.readBundle(DIR, id, 2)).toBe(v2);
    expect(await tasks(id), "новых задач фото нет: комнаты уже сняты в этой расстановке").toEqual(tasksBefore);
    expect(calls).toEqual([{ jobId: id, versionAtCall: 2 }]);
  });

  it("пока шла сборка, страница успела смениться (stale): публикации нет, замена failed с кодом stale, версия, страница и фото не тронуты; свежая замена потом проходит", async () => {
    const { id, editKey } = await tour();
    const l = await queue(id, 1);                                      // замена собирается на версии 1
    const other = scene(id, OLD_SOFA) + "   ";                         // пока она собиралась, страницу опубликовали иначе — версия 2
    await bundles.writeBundle(DIR, id, 2, other);
    await pg`update trial_jobs set bundle_version = 2, result_version = 2, bundle_hash = ${sha(other)} where id = ${id}`;
    const working = await jobRow(id);
    const batchesBefore = await batches(id);
    expect(await publish(l, scene(id, NEW_SOFA))).toBe("stale");
    expect(await rebuildRow(l.id)).toMatchObject({ status: "failed", error_code: "stale" });
    expect(await jobRow(id)).toEqual(working);
    expect(await jobRow(id)).toMatchObject({ bundle_version: 2, edit_key_hash: editKey });
    expect(await bundles.readBundle(DIR, id, 3), "устаревшую сборку не публикуют").toBeNull();
    expect(await bundles.readBundle(DIR, id, 2)).toBe(other);
    expect(await files.jobRelease(DIR, id)).toBe(RELEASE1);
    expect(await batches(id)).toEqual(batchesBefore);
    expect(await tasks(id)).toHaveLength(0);
    const fresh = await queue(id, 2);                                  // замена, собранная уже на версии 2, публикуется
    expect(await publish(fresh, scene(id, NEW_SOFA))).toMatchObject({ version: 3, repeated: false });
  });

  it("задание перестало быть «готово» (снято, ушло из готовых), пока шла сборка: публикации нет, замена failed с кодом stale, версия и файлы не тронуты", async () => {
    const { id } = await tour();
    const l = await queue(id, 1);
    await pg`update trial_jobs set status = 'failed' where id = ${id}`;
    expect(await publish(l, scene(id, NEW_SOFA))).toBe("stale");
    expect(await rebuildRow(l.id)).toMatchObject({ status: "failed", error_code: "stale" });
    expect(await jobRow(id)).toMatchObject({ status: "failed", bundle_version: 1, result_version: 1, bundle_hash: sha(scene(id, OLD_SOFA)) });
    expect(await bundles.readBundle(DIR, id, 2)).toBeNull();
    expect(await files.jobRelease(DIR, id)).toBe(RELEASE1);
  });

  it("публикация с чужим заданием (строка очереди относится к другому туру): lease_lost, оба тура не тронуты, замена остаётся в работе; своя публикация проходит", async () => {
    const a = await tour(), b = await tour();
    const l = await queue(a.id, 1);
    expect(await publish({ ...l, jobId: b.id }, scene(b.id, NEW_SOFA))).toBe("lease_lost");
    expect(await jobRow(a.id)).toMatchObject({ bundle_version: 1, result_version: 1 });
    expect(await jobRow(b.id)).toMatchObject({ bundle_version: 1, result_version: 1 });
    expect(await bundles.readBundle(DIR, b.id, 2), "у чужого тура новой версии нет").toBeNull();
    expect(await rebuildRow(l.id)).toMatchObject({ status: "running" });
    expect(await publish(l, scene(a.id, NEW_SOFA))).toMatchObject({ version: 2, repeated: false });
  });

  it("замена бесплатная: журнал пакета партнёра до и после не меняется — ни при успешной, ни при неудавшейся, ни при повторе; фото платит не пакет партнёра", async () => {
    const { id, partner } = await tour(true);
    const before = await ledgerOf(partner!);
    expect(before.map((r) => r.kind)).toEqual(["test", "reserve", "charge"]);
    await confirmedFirst(id);
    expect(await ledgerOf(partner!)).toEqual(before);
    const bad = await queue(id, 2);
    expect(await fail(bad, "regress")).toBe("failed");
    expect(await ledgerOf(partner!)).toEqual(before);
    const ok = await queue(id, 2);
    expect(await publish(ok, scene(id, NEW_SOFA))).toMatchObject({ version: 3 });
    expect(await publish(ok, scene(id, NEW_SOFA))).toMatchObject({ version: 3, repeated: true });
    expect(await ledgerOf(partner!)).toEqual(before);
    expect((await batches(id)).length).toBe(2);                         // фото поставлены в свою очередь со своим потолком, не из пакета партнёра
  });
});
