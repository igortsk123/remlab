import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";

import { bundleOf } from "./_trial-bundle-db";
import { png, sampleResult } from "./_trial-helpers";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z4431 (доделка к Z4418, «пересборка по агенту»): ветки отказа и повтора подтверждения планировки, которых тест Z4418 не видит, на НАСТОЯЩЕЙ Postgres.
// Ручка `POST /api/trial/[id]/confirm` вызывается напрямую (как в Z4418 и `_trial-confirm-db.ts`), код lib/app не менялся. Что проверяется:
//  1) задание не готово — 409 `not_ready`, пересборки нет; нет файла данных страницы нужной версии — тоже `not_ready`; пока идёт сборка мебели (`running`) — принимается;
//  2) чужой ключ редактирования или задание без ключа — 403 `forbidden` (раньше проверки версии), пересборки нет;
//  3) истёкшее задание (статус `expired` или срок результата прошёл) — 410 `expired`, пересборки нет;
//  4) повтор с тем же `request_id` отдаёт те же счётчики `confirmed` (комнаты и проёмы), что первый ответ, и ту же пересборку;
//  5) версия с готовой мебелью («Всё верно» без правок) закрывается мгновенно, без пересборки; с черновиком, с галочкой «размеры верны» или без мебели — пересборка в очереди.
// Гоняется только при TEST_DATABASE_URL (пустая база), иначе пропускается. Свои данные: файл Z4418 не трогает.
const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `lk-agent-confirm-refuse-${process.pid}`);
const TOKEN = "w".repeat(40);
const KEY = "C".repeat(22);
const OTHER_KEY = "D".repeat(22);
const sha = (s: string) => createHash("sha256").update(s).digest("hex");
const PIN = async (): Promise<"exists"> => "exists";

const room = (id: string, src: string, x: number, kind: string) =>
  ({ id, src_id: src, name: id.toUpperCase(), kind, areaM2: 12, bbox: { x, y: 0, w: 400, d: 300 }, contour: [], flags: [] });
const panel = () => ({ id: "p0", title: "", rooms: [room("living", "r1", 0, "living"), room("bedroom-1", "r2", 400, "bedroom"), room("bedroom-2", "r3", 800, "bedroom")],
  openings: [{ kind: "door", c: [400, 150], widthCm: 80, exterior: false }] });
/** План без мебели (режим «стены»): спальня 2 ждёт проверки, фото по ней нельзя. */
const planBundle = (id: string) => JSON.stringify(bundleOf(id, {
  rev: 1,
  apartment_rooms: [{ id: "living", titleRu: "Гостиная", furniture_state: "ready", photo_ok: true },
    { id: "bedroom-1", titleRu: "Спальня 1", furniture_state: "ready", photo_ok: true },
    { id: "bedroom-2", titleRu: "Спальня 2", furniture_state: "awaiting_check", photo_ok: false }],
  trial: { job_id: id, panels: [panel()] },
}));
/** Версия с уже собранной мебелью (`complete`, значки на плане, ни одна комната не ждёт): у спальни 2 честный отказ — он тоже окончательный. */
const furnishedBundle = (id: string) => JSON.stringify(bundleOf(id, {
  rev: 1,
  apartment_rooms: [{ id: "living", titleRu: "Гостиная", furniture_state: "ready", photo_ok: false },
    { id: "bedroom-1", titleRu: "Спальня 1", furniture_state: "ready", photo_ok: false },
    { id: "bedroom-2", titleRu: "Спальня 2", furniture_state: "refused", furniture_text: "Не удалось подобрать мебель для этой комнаты.", photo_ok: false }],
  trial: { job_id: id, complete: true, mebel_znachki: true, panels: [{ ...panel(), openings: [] }] },
}));

describe.skipIf(!URL)("подтверждение планировки агентом: не готово, чужой ключ, истекло, повтор, мгновенное закрытие (real postgres)", () => {
  let pg: ReturnType<typeof postgresT>;
  let dbLock: TrialDbLock | undefined;
  let repo: typeof import("@/lib/trial/repo-worker");
  let create: typeof import("@/lib/trial/repo-create");
  let token: typeof import("@/lib/token");

  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    process.env.TRIAL_WORKER_TOKEN = TOKEN;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) {
        await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
      }
    });
    repo = await import("@/lib/trial/repo-worker");
    create = await import("@/lib/trial/repo-create");
    token = await import("@/lib/token");
  }, TRIAL_DB_LOCK_WAIT_MS);

  beforeEach(async () => {
    await pg`delete from trial_jobs`;
    await pg`delete from trial_workers`;
    await pg`delete from rate_limits where key like 'trial%'`;
    await fs.rm(DIR, { recursive: true, force: true });
    await fs.mkdir(DIR, { recursive: true });
    process.env.TRIAL_QUEUE_MAX = "50";
  });

  afterAll(async () => {
    await pg?.unsafe("delete from trial_jobs");                                                   // за собой: другие файлы на той же базе видят чистую
    await pg?.end();
    await dbLock?.release();
    await fs.rm(DIR, { recursive: true, force: true });
    delete process.env.DATABASE_URL;
  });

  const withKey = async (id: string): Promise<void> => {
    const { editKeyHash } = await import("@/lib/trial/edit-key");
    await pg`update trial_jobs set edit_key_hash = ${editKeyHash(KEY)} where id = ${id}`;
  };
  /** Задание в очереди (ни один воркер его не взял), ключ редактирования выдан. */
  const queuedJob = async (): Promise<string> => {
    const id = token.randomToken();
    const partPath = path.join(DIR, `${id}.part`);
    await fs.writeFile(partPath, png(100));
    await create.commitUpload({ partPath, mime: "image/png", bytes: 100, inputHash: "h".repeat(64), listing: "L 4.0 x 3.0" }, id, DIR);
    await withKey(id);
    return id;
  };
  /** Задание взято воркером и данные страницы опубликованы (версия 1); `finish` — принят результат (статус done), иначе сборка мебели «идёт» (running). */
  const builtJob = async (bundle: (id: string) => string = planBundle, finish = true): Promise<string> => {
    const id = await queuedJob();
    const a = (await repo.claim(`w-${id}`))!;
    const f = { id, attempt: a.attempt, leaseToken: a.leaseToken };
    const { publishBundle } = await import("@/lib/trial/repo-bundle");
    await publishBundle(f, bundle(id), sha(bundle(id)), DIR, PIN);
    if (finish) await repo.acceptResult(f, JSON.stringify(sampleResult()), "r".repeat(64));
    return id;
  };
  const confirm = async (id: string, over: Record<string, unknown> = {}) => {
    const mod = await import("@/app/api/trial/[id]/confirm/route");
    const body = { k: KEY, request_id: `req-${token.randomToken().slice(0, 12)}`, base_version: 1, rooms_ok: [], ...over };
    const r = await mod.POST(new Request(`http://app/api/trial/${id}/confirm`, { method: "POST", body: JSON.stringify(body) }), { params: Promise.resolve({ id }) });
    return { status: r.status, body: (await r.json()) as Record<string, unknown> };
  };
  /** Черновик правки комнаты (не подтверждён): «Спальня 1» → 460 × 345. */
  const draft = async (id: string) => {
    const mod = await import("@/app/api/trial/[id]/room-edit/route");
    const body = { k: KEY, request_id: `req-${token.randomToken().slice(0, 12)}`, base_version: 1, room: "bedroom-1", name: "Спальня 1", w_cm: 460, d_cm: 345, draft: true };
    const r = await mod.POST(new Request(`http://app/api/trial/${id}/room-edit`, { method: "POST", body: JSON.stringify(body) }), { params: Promise.resolve({ id }) });
    return { status: r.status, body: (await r.json()) as Record<string, unknown> };
  };
  const rebuilds = (id: string) => pg`select id, kind, status, result_version, progress->>'instant' as instant from trial_rebuilds where job_id = ${id} order by created_at`;
  const edits = (id: string) => pg`select room_key, dims_ok, built from trial_room_edits where job_id = ${id} order by room_key`;

  it("контроль: готовое задание, свой ключ, верная версия — принято, одна пересборка (отличает принятое от отказов ниже)", async () => {
    const id = await builtJob();
    expect(await confirm(id)).toMatchObject({ status: 202, body: { ok: true, repeated: false, rebuild: { status: "queued" } } });
    expect(await rebuilds(id)).toHaveLength(1);
  });

  it("1) задание не готово: 409 not_ready (не stale, не busy), пересборки и правок нет; нет файла нужной версии — тоже not_ready; идёт сборка мебели — принимается", async () => {
    const nofile = await builtJob();
    await pg`update trial_jobs set bundle_version = 2 where id = ${nofile}`;                        // версия 2 в базе, файла данных страницы этой версии нет
    expect(await confirm(nofile, { base_version: 2 })).toMatchObject({ status: 409, body: { error: "not_ready" } });
    expect(await rebuilds(nofile)).toHaveLength(0);
    const running = await builtJob(planBundle, false);                                              // план (стены) показан, мебель ещё собирается
    expect((await pg`select status from trial_jobs where id = ${running}`)[0]!.status).toBe("running");
    expect(await confirm(running)).toMatchObject({ status: 202, body: { ok: true, repeated: false } });
    expect(await rebuilds(running)).toHaveLength(1);
    const wait = await queuedJob();
    expect(await confirm(wait)).toMatchObject({ status: 409, body: { ok: false, error: "not_ready" } });
    expect(await confirm(wait, { base_version: 3, rooms_ok: ["bedroom-2"] })).toMatchObject({ status: 409, body: { error: "not_ready" } });
    expect(await rebuilds(wait)).toHaveLength(0);
    expect(await edits(wait)).toHaveLength(0);
  });

  it("2) чужой ключ и задание без ключа: 403 forbidden, даже при устаревшей версии страницы; пересборки и правок нет", async () => {
    const id = await builtJob();
    expect(await confirm(id, { k: OTHER_KEY })).toMatchObject({ status: 403, body: { ok: false, error: "forbidden" } });
    expect(await confirm(id, { k: OTHER_KEY, base_version: 7, rooms_ok: ["bedroom-2"] })).toMatchObject({ status: 403, body: { error: "forbidden" } });
    await pg`update trial_jobs set edit_key_hash = null where id = ${id}`;
    expect(await confirm(id)).toMatchObject({ status: 403, body: { error: "forbidden" } });
    expect(await rebuilds(id)).toHaveLength(0);
    expect(await edits(id)).toHaveLength(0);
    await withKey(id);
    expect(await confirm(id)).toMatchObject({ status: 202 });                                      // свой ключ вернули — принимается
  });

  it("3) истёкшее задание: 410 expired (статус expired и срок результата прошёл — оба пути), пересборки нет", async () => {
    const byStatus = await builtJob();
    await pg`update trial_jobs set status = 'expired' where id = ${byStatus}`;
    expect(await confirm(byStatus)).toMatchObject({ status: 410, body: { ok: false, error: "expired" } });
    const byTerm = await builtJob();
    await pg`update trial_jobs set result_expires_at = now() - interval '1 hour' where id = ${byTerm}`;
    expect(await confirm(byTerm)).toMatchObject({ status: 410, body: { error: "expired" } });
    expect(await rebuilds(byStatus)).toHaveLength(0);
    expect(await rebuilds(byTerm)).toHaveLength(0);
    const live = await builtJob();
    await pg`update trial_jobs set result_expires_at = now() + interval '1 hour' where id = ${live}`;
    expect(await confirm(live)).toMatchObject({ status: 202 });                                    // срок впереди — принимается
  });

  it("4) повтор того же request_id: те же счётчики confirmed (комнаты и проёмы), та же пересборка, второй нет; черновик подтверждён один раз", async () => {
    const id = await builtJob();
    expect(await draft(id)).toMatchObject({ status: 200, body: { ok: true, draft: true } });
    const same = { request_id: "req-repeat-counts-1" };
    const first = await confirm(id, same);
    expect(first).toMatchObject({ status: 202, body: { ok: true, repeated: false, confirmed: { rooms: 1, openings: 0 } } });
    const rid = (first.body.rebuild as { id: string }).id;
    expect(await confirm(id, same)).toMatchObject({ status: 202, body: { ok: true, repeated: true, rebuild: { id: rid, status: "queued" }, confirmed: { rooms: 1, openings: 0 } } });
    expect((await confirm(id, same)).body.confirmed).toEqual(first.body.confirmed);                // и третий раз — то же самое
    expect(await rebuilds(id)).toHaveLength(1);
    expect(await edits(id)).toMatchObject([{ room_key: "p0|r2", built: false }]);
  });

  it("5) версия с готовой мебелью: «Всё верно» без правок закрывается сразу (done, без очереди); с черновиком, галочкой «размеры верны» или без мебели — пересборка в очереди", async () => {
    const plain = await builtJob(furnishedBundle);
    const r = await confirm(plain, { request_id: "req-instant-0001" });
    expect(r).toMatchObject({ status: 202, body: { ok: true, repeated: false, rebuild: { status: "done" }, confirmed: { rooms: 0, openings: 0 } } });
    const rid = (r.body.rebuild as { id: string }).id;
    expect(await rebuilds(plain)).toEqual([{ id: rid, kind: "edit", status: "done", result_version: 1, instant: "true" }]);
    expect(await edits(plain)).toHaveLength(0);
    expect(await confirm(plain, { request_id: "req-instant-0001" })).toMatchObject({ status: 202, body: { repeated: true, rebuild: { id: rid, status: "done" } } });

    const withDraft = await builtJob(furnishedBundle);
    expect(await draft(withDraft)).toMatchObject({ status: 200 });
    expect(await confirm(withDraft)).toMatchObject({ status: 202, body: { repeated: false, rebuild: { status: "queued" }, confirmed: { rooms: 1, openings: 0 } } });
    expect(await rebuilds(withDraft)).toMatchObject([{ status: "queued", instant: null }]);

    const withTick = await builtJob(furnishedBundle);
    expect(await confirm(withTick, { rooms_ok: ["bedroom-2"] })).toMatchObject({ status: 202, body: { rebuild: { status: "queued" } } });
    expect(await rebuilds(withTick)).toMatchObject([{ status: "queued", instant: null }]);
    expect(await edits(withTick)).toMatchObject([{ room_key: "p0|r3", dims_ok: true, built: false }]);

    const noFurniture = await builtJob(planBundle);
    expect(await confirm(noFurniture)).toMatchObject({ status: 202, body: { rebuild: { status: "queued" } } });
    expect(await rebuilds(noFurniture)).toMatchObject([{ status: "queued", instant: null }]);
  });
});
