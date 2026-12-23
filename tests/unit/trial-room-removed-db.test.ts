import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";

import { bundleOf } from "./_trial-bundle-db";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { png, sampleResult } from "./_trial-helpers";

// Удаление лоджии/балкона целиком на НАСТОЯЩЕЙ Postgres (владелец TG 7357, `db/init/062`): строка комнаты с `removed`, только черновиком,
// обычная комната тоже (TG 7402), но не последняя жилая — 422 `last_room`; повтор `request_id`, GET edits отдаёт `removed`, «Подтвердить» переносит признак, откат снимает строку.
// Свой файл со своей схемой — как `trial-stena-razrez-db.test.ts`. Гоняется только при TEST_DATABASE_URL.

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `trial-removed-${process.pid}`);
const KEY = "E".repeat(22);
const sha = (s: string) => createHash("sha256").update(s).digest("hex");
const PIN = async (): Promise<"exists"> => "exists";

const room = (id: string, src: string, x: number, w: number, name: string, kind: string, flags: string[] = []) =>
  ({ id, src_id: src, name, kind, areaM2: 6, bbox: { x, y: 0, w, d: 300 }, contour: [[x, 0], [x + w, 0], [x + w, 300], [x, 300]], flags });
const planBundle = (id: string) => JSON.stringify(bundleOf(id, {
  rev: 1,
  apartment_rooms: [{ id: "living", titleRu: "Гостиная", furniture_state: "ready" }, { id: "balcony", titleRu: "Лоджия", furniture_state: "ready" },
    { id: "bed", titleRu: "Спальня", furniture_state: "ready" }],
  trial: { job_id: id, panels: [{ id: "p0", title: "", rooms: [room("living", "r1", 0, 400, "LIVING ROOM", "living"),
    room("balcony", "r2", 400, 150, "LOGGIA", "other", ["outdoor"]), room("bed", "r3", 550, 300, "BEDROOM", "bedroom")] }] },
}));

let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let repo: typeof import("@/lib/trial/repo-worker");
let create: typeof import("@/lib/trial/repo-create");
let n = 0;

async function doneJob(): Promise<string> {
  const { randomToken } = await import("@/lib/token");
  const id = randomToken();
  const partPath = path.join(DIR, `${id}.part`);
  await fs.writeFile(partPath, png(100));
  await create.commitUpload({ partPath, mime: "image/png", bytes: 100, inputHash: "h".repeat(64), listing: "L 4.0 x 3.0" }, id, DIR);
  const a = (await repo.claim(`w-${id}`))!;
  const f = { id, attempt: a.attempt, leaseToken: a.leaseToken };
  const { publishBundle } = await import("@/lib/trial/repo-bundle");
  const text = planBundle(id);
  await publishBundle(f, text, sha(text), DIR, PIN);
  await repo.acceptResult(f, JSON.stringify(sampleResult()), "r".repeat(64));
  const { editKeyHash } = await import("@/lib/trial/edit-key");
  await pg`update trial_jobs set edit_key_hash = ${editKeyHash(KEY)} where id = ${id}`;
  return id;
}

async function send(id: string, b: Record<string, unknown>) {
  const { POST } = await import("@/app/api/trial/[id]/room-edit/route");
  const r = await POST(new Request(`http://app/api/trial/${id}/room-edit`, { method: "POST", headers: { "x-forwarded-for": `10.77.${process.pid % 250}.${(++n % 250) + 1}` }, body: JSON.stringify(b) }), { params: Promise.resolve({ id }) });
  return { status: r.status, body: (await r.json()) as Record<string, unknown> };
}
const gone = (over: Record<string, unknown> = {}) => ({ k: KEY, request_id: `gone-${String(++n).padStart(7, "0")}`, base_version: 1, room: "balcony",
  name: "Лоджия", w_cm: 100, d_cm: 100, draft: true, remove: true, ...over });
const rowsOf = (id: string) => pg`select room_key, src_id, name, removed, draft, confirmed_at from trial_room_edits where job_id = ${id} order by room_key`;

describe.skipIf(!URL)("удаление лоджии/балкона целиком (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);                                       // общая БД: `delete from trial_jobs` ниже — только под замком (файлы по одному)
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    process.env.TRIAL_WORKER_TOKEN = "w".repeat(40);
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) {
        await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
      }
    });
    repo = await import("@/lib/trial/repo-worker");
    create = await import("@/lib/trial/repo-create");
  }, TRIAL_DB_LOCK_WAIT_MS);
  beforeEach(async () => {
    await pg`delete from trial_jobs`;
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

  it("миграция 062 повторяется; столбец removed по умолчанию false", async () => {
    const text = await fs.readFile(path.join(process.cwd(), "db/init/062-trial-room-removed.sql"), "utf8");
    await pg.unsafe(text);
    await pg.unsafe(text);
    const [c] = await pg`select data_type, column_default from information_schema.columns where table_name = 'trial_room_edits' and column_name = 'removed'`;
    expect(c).toEqual({ data_type: "boolean", column_default: "false" });
  });

  it("лоджия: черновик `removed`, пересборки нет; GET edits отдаёт removed; повтор request_id — repeated", async () => {
    const id = await doneJob();
    const b = gone();
    expect(await send(id, b)).toMatchObject({ status: 200, body: { ok: true, repeated: false, draft: true, edit: null } });
    const rows = await rowsOf(id);
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ room_key: "p0|r2", removed: true, confirmed_at: null });
    expect((await pg`select count(*)::int as c from trial_rebuilds where job_id = ${id} and kind = 'edit'`)[0]).toEqual({ c: 0 });
    const { editsView } = await import("@/lib/trial/repo-plan-status");
    const v = (await editsView(id, KEY)) as { drafts: number; rooms: { room: string | null; removed?: boolean }[] };
    expect(v.drafts).toBe(1);
    expect(v.rooms).toMatchObject([{ room: "balcony", removed: true }]);
    expect(await send(id, b)).toMatchObject({ status: 200, body: { repeated: true } });
    expect(await rowsOf(id)).toHaveLength(1);
  });

  it("обычная комната удаляется черновиком; последнюю жилую (после неё) — 422 last_room, строки нет; не черновиком / с контуром — 400", async () => {
    const id = await doneJob();
    expect(await send(id, gone({ room: "living", name: "Гостиная" }))).toMatchObject({ status: 200, body: { ok: true } });
    expect(await rowsOf(id)).toMatchObject([{ room_key: "p0|r1", removed: true }]);
    expect(await send(id, gone({ room: "bed", name: "Спальня" }))).toMatchObject({ status: 422, body: { error: "last_room" } });
    expect(await rowsOf(id)).toHaveLength(1);
    expect(await send(id, gone({ room: "balcony" }))).toMatchObject({ status: 200 });
    expect(await send(id, gone({ draft: false }))).toMatchObject({ status: 400 });
    expect(await send(id, gone({ contour: [[0, 0], [100, 0], [100, 100], [0, 100]] }))).toMatchObject({ status: 400 });
    expect(await send(id, gone({ room: "kitchen-9" }))).toMatchObject({ status: 422, body: { error: "bad_room" } });
    expect(await rowsOf(id)).toHaveLength(2);
  });

  it("«Подтвердить» переносит removed в строку (draft снят), воркер получает правку с removed", async () => {
    const id = await doneJob();
    await send(id, gone());
    const { confirmDrafts } = await import("@/lib/trial/repo-draft");
    const { db } = await import("@/lib/db");
    await db().transaction((tx) => confirmDrafts(tx, id, "rb-confirm-1"));
    const [row] = await rowsOf(id);
    expect(row).toMatchObject({ removed: true, draft: null });
    expect(row!.confirmed_at).not.toBeNull();
    const { loadEdits } = await import("@/lib/trial/fon-save");
    const eff = await loadEdits((s) => db().execute(s).then((r) => r as never), id, false);
    expect(eff.rooms).toMatchObject([{ panel: "p0", srcId: "r2", removed: true }]);
  });

  it("правка другой комнаты не трогает признак removed у лоджии", async () => {
    const id = await doneJob();
    await send(id, gone());
    await send(id, { k: KEY, request_id: "back-0000001", base_version: 1, room: "living", name: "Зал", w_cm: 400, d_cm: 300, draft: true });
    const rows = await rowsOf(id);
    expect(rows.map((r) => [r.room_key, r.removed])).toEqual([["p0|r1", false], ["p0|r2", true]]);
  });
});
