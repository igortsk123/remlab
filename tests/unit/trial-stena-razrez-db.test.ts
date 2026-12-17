import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

import { bundleOf } from "./_trial-bundle-db";
import { png, sampleResult } from "./_trial-helpers";

// Разрез комнаты новой стеной на НАСТОЯЩЕЙ Postgres (Z44 К9, `db/init/059`): пара строк в одной транзакции, 422-коды, повтор `request_id`,
// откат (↶ / «Удалить») снимает обе, перечитывание плана снимает часть Б и оставляет родителя целой комнатой. Гоняется только при TEST_DATABASE_URL.
// Свой файл со своей схемой: пересечения с `trial-claim.test.ts` нет — тот чистит `trial_jobs` перед каждым тестом, этот — только свои задания.

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `trial-razrez-${process.pid}`);
const KEY = "E".repeat(22);
const sha = (s: string) => createHash("sha256").update(s).digest("hex");
const PIN = async (): Promise<"exists"> => "exists";
const LINE = [[200, 0], [200, 300]];

const room = (id: string, src: string, x: number, name: string, kind: string) =>
  ({ id, src_id: src, name, kind, areaM2: 12, bbox: { x, y: 0, w: 400, d: 300 }, contour: [[x, 0], [x + 400, 0], [x + 400, 300], [x, 300]], flags: [] });
const planBundle = (id: string, openings: unknown[] = []) => JSON.stringify(bundleOf(id, {
  rev: 1,
  apartment_rooms: [{ id: "living", titleRu: "Гостиная", furniture_state: "ready" }, { id: "bedroom-1", titleRu: "Спальня 1", furniture_state: "ready" }],
  trial: { job_id: id, panels: [{ id: "p0", title: "", openings, rooms: [room("living", "r1", 0, "LIVING ROOM", "living"),
    room("bedroom-1", "r2", 400, "BEDROOM 1", "bedroom")] }] },
}));

let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let repo: typeof import("@/lib/trial/repo-worker");
let create: typeof import("@/lib/trial/repo-create");
let n = 0;

async function doneJob(openings: unknown[] = []): Promise<string> {
  const { randomToken } = await import("@/lib/token");
  const id = randomToken();
  const partPath = path.join(DIR, `${id}.part`);
  await fs.writeFile(partPath, png(100));
  await create.commitUpload({ partPath, mime: "image/png", bytes: 100, inputHash: "h".repeat(64), listing: "L 4.0 x 3.0" }, id, DIR);
  const a = (await repo.claim(`w-${id}`))!;
  const f = { id, attempt: a.attempt, leaseToken: a.leaseToken };
  const { publishBundle } = await import("@/lib/trial/repo-bundle");
  const text = planBundle(id, openings);
  await publishBundle(f, text, sha(text), DIR, PIN);
  await repo.acceptResult(f, JSON.stringify(sampleResult()), "r".repeat(64));
  const { editKeyHash } = await import("@/lib/trial/edit-key");
  await pg`update trial_jobs set edit_key_hash = ${editKeyHash(KEY)} where id = ${id}`;
  return id;
}

async function send(id: string, b: Record<string, unknown>) {
  const { POST } = await import("@/app/api/trial/[id]/room-edit/route");
  const r = await POST(new Request(`http://app/api/trial/${id}/room-edit`, { method: "POST", body: JSON.stringify(b) }), { params: Promise.resolve({ id }) });
  return { status: r.status, body: (await r.json()) as Record<string, unknown> };
}
const cut = (over: Record<string, unknown> = {}) => ({ k: KEY, request_id: `cut-${String(++n).padStart(7, "0")}`, base_version: 1, room: "living",
  name: "Гостиная", w_cm: 400, d_cm: 300, draft: true, split: { line: LINE }, ...over });
const rowsOf = (id: string) => pg`select room_key, src_id, name, kind, w_cm, d_cm, contour, split, confirmed_at from trial_room_edits where job_id = ${id} order by room_key`;

describe.skipIf(!URL)("разрез комнаты новой стеной (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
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

  it("миграция 059 повторяется; колонка split и check на форму", async () => {
    const text = await fs.readFile(path.join(process.cwd(), "db/init/059-trial-room-split.sql"), "utf8");
    await pg.unsafe(text);
    await pg.unsafe(text);
    const [c] = await pg`select data_type from information_schema.columns where table_name = 'trial_room_edits' and column_name = 'split'`;
    expect(c).toEqual({ data_type: "jsonb" });
    const id = await doneJob();
    await expect(pg`insert into trial_room_edits (job_id, room_key, panel, src_id, anchor, name, kind, split)
      values (${id}, 'p0|x', 'p0', 'x', '{"x":0.5,"y":0.5}'::jsonb, 'n', 'other', '{"of": 1}'::jsonb)`).rejects.toThrow();
  });

  it("разрез черновиком: родитель — часть А, часть Б — вторая строка; площади в сумме = исходной; GET edits отдаёт обе", async () => {
    const id = await doneJob();
    const r = await send(id, cut({ name: "Гостиная", split: { line: LINE, names: ["Гостиная", "Кабинет"] } }));
    expect(r).toMatchObject({ status: 200, body: { ok: true, repeated: false, draft: true, edit: null } });
    const rows = await rowsOf(id);
    expect(rows).toHaveLength(2);
    const a = rows.find((x) => x.room_key === "p0|r1")!;
    const b = rows.find((x) => x.room_key !== "p0|r1")!;
    expect(a.split).toBeNull();
    expect(b.src_id).toMatch(/^s/);
    expect(b.split).toEqual({ of: "p0|r1", line: LINE });
    expect(b.name).toBe("Кабинет");
    expect(b.confirmed_at).toBeNull();
    const area = (c: unknown) => { const p = c as [number, number][]; return Math.abs(p.reduce((s, q, i) => s + q[0] * p[(i + 1) % p.length]![1] - p[(i + 1) % p.length]![0] * q[1], 0)) / 2; };
    expect(area(a.contour) + area(b.contour)).toBe(400 * 300);
    const { editsView } = await import("@/lib/trial/repo-plan-status");
    const v = (await editsView(id, KEY)) as { drafts: number; rooms: { srcId: string; split?: { of: string } }[] };
    expect(v.drafts).toBe(2);
    expect(v.rooms.filter((x) => x.split).map((x) => x.split!.of)).toEqual(["p0|r1"]);
  });

  it("повтор того же request_id — repeated: true, строк не больше", async () => {
    const id = await doneJob();
    const b = cut();
    expect(await send(id, b)).toMatchObject({ status: 200, body: { repeated: false } });
    expect(await send(id, b)).toMatchObject({ status: 200, body: { repeated: true } });
    expect(await rowsOf(id)).toHaveLength(2);
  });

  it("откат ↶ / «Удалить»: комнату вернули к построенному — обе строки сняты", async () => {
    const id = await doneJob();
    await send(id, cut());
    expect(await rowsOf(id)).toHaveLength(2);
    const back = await send(id, { k: KEY, request_id: "back-0000001", base_version: 1, room: "living", name: "LIVING ROOM", w_cm: 400, d_cm: 300, draft: true,
      contour: [[0, 0], [400, 0], [400, 300], [0, 300]] });
    expect(back.status).toBe(200);
    expect(await rowsOf(id)).toHaveLength(0);
  });

  it("422: конец в воздухе → split_bad; часть < 50 см → split_small; проём на линии → split_on_opening", async () => {
    const id = await doneJob([{ kind: "door", c: [200, 0], widthCm: 80 }]);
    expect(await send(id, cut({ split: { line: [[200, 50], [200, 250]] } }))).toMatchObject({ status: 422, body: { error: "split_bad" } });
    expect(await send(id, cut({ split: { line: [[30, 0], [30, 300]] } }))).toMatchObject({ status: 422, body: { error: "split_small" } });
    expect(await send(id, cut({ split: { line: LINE } }))).toMatchObject({ status: 422, body: { error: "split_on_opening" } });
    expect(await send(id, cut({ split: { line: [[250, 0], [250, 300]] } }))).toMatchObject({ status: 200 });          // проём в 50 см от линии: можно
    expect(await rowsOf(id)).toHaveLength(2);
    expect(await send(id, cut({ split: { line: LINE }, draft: false }))).toMatchObject({ status: 400 });             // не черновиком — нельзя
  });

  it("перечитывание плана: часть Б снята, у родителя контур и габариты сняты — комната целая, имя цело", async () => {
    const id = await doneJob();
    await send(id, cut({ name: "Зал" }));
    await pg`update trial_room_edits set confirmed_at = now() where job_id = ${id}`;
    const { applyReparseMap } = await import("@/lib/trial/repo-reparse-map");
    const { db } = await import("@/lib/db");
    const dropped = await db().transaction((tx) => applyReparseMap(tx, id, { rooms: [{ panel: "p0", from: "r1", to: "r1", anchor: { x: 0.25, y: 0.5 } }], openings: [] } as never));
    expect(dropped).toHaveLength(1);
    expect(dropped[0]).toMatchObject({ kind: "room", code: "gone" });
    const rows = await rowsOf(id);
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ room_key: "p0|r1", name: "Зал", contour: null, w_cm: null, d_cm: null, split: null });
  });
});
