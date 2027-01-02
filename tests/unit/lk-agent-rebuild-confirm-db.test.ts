import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";

import { bundleOf } from "./_trial-bundle-db";
import { png, sampleResult } from "./_trial-helpers";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z4418 (доделка к Z4190, «пересборка по агенту»): ветки подтверждения планировки агентом, которых e2e Z4190 не видит, на НАСТОЯЩЕЙ Postgres.
// Ручка `POST /api/trial/[id]/confirm` и `GET …/rebuild-status` вызываются напрямую (как в `_trial-confirm-db.ts`), код lib/app не менялся:
//  1) страница устарела (`base_version` не равна текущей версии) — 409 `stale` и номер текущей версии, пересборки и правок нет;
//  2) комната не из этой планировки в `rooms_ok` — 422 `bad_rooms`, пересборки и правок нет;
//  3) `rooms_ok` — как в коде: у комнаты без права на фото (`photo_ok: false`, гостиная/спальня) галочка — правка пересборки (`dims_ok`, `built = false`,
//     комната в ходе); у остальных — запоминается без пересчёта (`built = true`, в ход не входит); без галочек строк правок нет;
//  4) в ожидании `done = 0`, `total` = число задетых комнат, у каждой «в очереди» (полоска хода);
//  5) повтор той же партии (тот же `request_id`) — тот же ответ и та же пересборка, второй нет; новое подтверждение при идущей — 409 `busy`.
// Гоняется только при TEST_DATABASE_URL (пустая база), иначе пропускается.
const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `lk-agent-confirm-${process.pid}`);
const TOKEN = "w".repeat(40);
const KEY = "C".repeat(22);
const sha = (s: string) => createHash("sha256").update(s).digest("hex");
const PIN = async (): Promise<"exists"> => "exists";

const room = (id: string, src: string, x: number, kind: string) =>
  ({ id, src_id: src, name: id.toUpperCase(), kind, areaM2: 12, bbox: { x, y: 0, w: 400, d: 300 }, contour: [], flags: [] });
/** Гостиная и спальня 1 — фото можно; спальня 2 — нельзя (масштаб не подтверждён): по ней галочка «размеры верны» меняет сборку. */
const planBundle = (id: string) => JSON.stringify(bundleOf(id, {
  rev: 1,
  apartment_rooms: [{ id: "living", titleRu: "Гостиная", furniture_state: "ready", photo_ok: true },
    { id: "bedroom-1", titleRu: "Спальня 1", furniture_state: "ready", photo_ok: true },
    { id: "bedroom-2", titleRu: "Спальня 2", furniture_state: "awaiting_check", photo_ok: false }],
  trial: { job_id: id, panels: [{ id: "p0", title: "", rooms: [room("living", "r1", 0, "living"), room("bedroom-1", "r2", 400, "bedroom"),
    room("bedroom-2", "r3", 800, "bedroom")], openings: [{ kind: "door", c: [400, 150], widthCm: 80, exterior: false }] }] },
}));

describe.skipIf(!URL)("подтверждение планировки агентом: ветки отказа, галочки, ход, повтор (real postgres)", () => {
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
    await pg?.end();
    await dbLock?.release();
    await fs.rm(DIR, { recursive: true, force: true });
    delete process.env.DATABASE_URL;
  });

  /** Готовое задание: план собран (версия 1), ключ редактирования выдан — как у агента на готовом туре. */
  const doneJob = async (): Promise<string> => {
    const id = token.randomToken();
    const partPath = path.join(DIR, `${id}.part`);
    await fs.writeFile(partPath, png(100));
    await create.commitUpload({ partPath, mime: "image/png", bytes: 100, inputHash: "h".repeat(64), listing: "L 4.0 x 3.0" }, id, DIR);
    const a = (await repo.claim(`w-${id}`))!;
    const f = { id, attempt: a.attempt, leaseToken: a.leaseToken };
    const { publishBundle } = await import("@/lib/trial/repo-bundle");
    await publishBundle(f, planBundle(id), sha(planBundle(id)), DIR, PIN);
    await repo.acceptResult(f, JSON.stringify(sampleResult()), "r".repeat(64));
    const { editKeyHash } = await import("@/lib/trial/edit-key");
    await pg`update trial_jobs set edit_key_hash = ${editKeyHash(KEY)} where id = ${id}`;
    return id;
  };
  const confirm = async (id: string, over: Record<string, unknown> = {}) => {
    const mod = await import("@/app/api/trial/[id]/confirm/route");
    const body = { k: KEY, request_id: `req-${token.randomToken().slice(0, 12)}`, base_version: 1, rooms_ok: [], ...over };
    const r = await mod.POST(new Request(`http://app/api/trial/${id}/confirm`, { method: "POST", body: JSON.stringify(body) }), { params: Promise.resolve({ id }) });
    return { status: r.status, body: (await r.json()) as Record<string, unknown> };
  };
  const status = async (id: string) => {
    const mod = await import("@/app/api/trial/[id]/rebuild-status/route");
    const r = await mod.GET(new Request(`http://app/api/trial/${id}/rebuild-status?k=${KEY}`), { params: Promise.resolve({ id }) });
    return { status: r.status, body: (await r.json()) as { version: number; rebuild: { id: string; kind: string; status: string; done: number; total: number; rooms: Record<string, string> } | null } };
  };
  const rebuilds = (id: string) => pg`select id, kind, status from trial_rebuilds where job_id = ${id} order by created_at`;
  const edits = (id: string) => pg`select room_key, dims_ok, built, rebuild_id from trial_room_edits where job_id = ${id} order by room_key`;

  it("контроль: верная версия страницы и пустые галочки — подтверждение принято, одна пересборка в очереди", async () => {
    const id = await doneJob();
    const r = await confirm(id);
    expect(r).toMatchObject({ status: 202, body: { ok: true, repeated: false, rebuild: { status: "queued" } } });
    expect(await rebuilds(id)).toHaveLength(1);
  });

  it("1) устаревшая версия страницы: 409 stale с текущей версией, пересборки и правок нет; с верной версией — принимается", async () => {
    const id = await doneJob();
    expect(await confirm(id, { base_version: 2 })).toMatchObject({ status: 409, body: { ok: false, error: "stale", version: 1 } });
    expect(await confirm(id, { base_version: 7, rooms_ok: ["bedroom-2"] })).toMatchObject({ status: 409, body: { error: "stale", version: 1 } });
    expect(await rebuilds(id)).toHaveLength(0);
    expect(await edits(id)).toHaveLength(0);
    expect((await status(id)).body.rebuild).toBeNull();
    expect(await confirm(id, { base_version: 1 })).toMatchObject({ status: 202 });
    expect(await rebuilds(id)).toHaveLength(1);
  });

  it("2) комната не из этой планировки: 422 bad_rooms, пересборки и правок нет — даже если рядом есть верная комната", async () => {
    const id = await doneJob();
    expect(await confirm(id, { rooms_ok: ["kitchen-9"] })).toMatchObject({ status: 422, body: { ok: false, error: "bad_rooms" } });
    expect(await confirm(id, { rooms_ok: ["bedroom-2", "kitchen-9"] })).toMatchObject({ status: 422, body: { error: "bad_rooms" } });
    expect(await rebuilds(id)).toHaveLength(0);
    expect(await edits(id)).toHaveLength(0);
    expect((await status(id)).body.rebuild).toBeNull();
    expect(await confirm(id, { rooms_ok: ["bedroom-2"] })).toMatchObject({ status: 202 });      // те же комнаты без чужой — принимается
  });

  it("3) rooms_ok: у комнаты без права на фото галочка — правка пересборки, у остальных — запомнена без пересчёта; без галочек правок нет", async () => {
    const none = await doneJob();
    expect((await confirm(none)).status).toBe(202);
    expect(await edits(none)).toHaveLength(0);                                                    // без галочек ничего не запомнено
    const id = await doneJob();
    const r = await confirm(id, { rooms_ok: ["living", "bedroom-2"] });
    expect(r.status).toBe(202);
    const rid = (r.body.rebuild as { id: string }).id;
    expect(await edits(id)).toMatchObject([
      { room_key: "p0|r1", dims_ok: true, built: true },                                           // гостиная с правом на фото: запомнена, пересчёта нет
      { room_key: "p0|r3", dims_ok: true, built: false, rebuild_id: rid }]);                       // спальня 2 без права на фото: в этой пересборке
    const st = (await status(id)).body.rebuild!;
    expect(Object.keys(st.rooms)).toEqual(["bedroom-2"]);                                          // в ходе — только она (галочка гостиной его не трогает)
  });

  it("4) в ожидании: done = 0, total = число задетых комнат, каждая «в очереди»; без задетых — total 0", async () => {
    const id = await doneJob();
    expect((await confirm(id, { rooms_ok: ["bedroom-2"] })).status).toBe(202);
    const st = await status(id);
    expect(st).toMatchObject({ status: 200, body: { version: 1, rebuild: { kind: "edit", status: "queued", done: 0, total: 1, rooms: { "bedroom-2": "queued" } } } });
    const empty = await doneJob();
    expect((await confirm(empty)).status).toBe(202);
    expect((await status(empty)).body.rebuild).toMatchObject({ status: "queued", done: 0, total: 0, rooms: {} });
  });

  it("5) повтор той же партии: тот же ответ и та же пересборка, второй нет; новое подтверждение при идущей — 409 busy", async () => {
    const id = await doneJob();
    const same = { request_id: "req-repeat-batch-1", rooms_ok: ["bedroom-2"] };
    const first = await confirm(id, same);
    expect(first.status).toBe(202);
    const rid = (first.body.rebuild as { id: string }).id;
    expect(await confirm(id, same)).toMatchObject({ status: 202, body: { ok: true, repeated: true, rebuild: { id: rid } } });
    expect(await confirm(id, same)).toMatchObject({ status: 202, body: { repeated: true, rebuild: { id: rid } } });
    expect(await rebuilds(id)).toEqual([{ id: rid, kind: "edit", status: "queued" }]);
    expect(await edits(id)).toHaveLength(1);                                                       // правки второй раз не записаны
    expect(await confirm(id, { rooms_ok: ["bedroom-2"] })).toMatchObject({ status: 409, body: { error: "busy" } });
    expect(await rebuilds(id)).toHaveLength(1);
  });
});
