import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";

import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z177 зона Е: серверное состояние фото комнат (`lib/trial/foto-actual.ts`, `db/init/098-trial-room-foto.sql`) на НАСТОЯЩЕЙ Postgres: подписи сцены по версиям, «устарело» держится в базе (не в
// браузере), неизменённая комната не пересчитывается (кадр остаётся), отчёт воркера применяется только к текущей версии, «готово» — по ответу сервиса кадров, покупателю — только актуальное.
// Гоняется только при TEST_DATABASE_URL (CI — job с сервисом postgres). Сервис кадров подменён готовым ответом: платных вызовов и сети нет.

const URL = process.env.TEST_DATABASE_URL;
const P = "foto-";
const sha = (s: string) => createHash("sha256").update(s).digest("hex");
const cams = (x: number) => [{ name: "C1", x, y: 20, rot: 136, fov: 90, pose: 3, pshift: 0.005 }, { name: "C2", x: x + 100, y: 200, rot: -40, fov: 84, pose: 3 }];
const item = (role: string, x: number) => ({ role, x, y: 50, rot: 0, w: 200, d: 90, h: 80, sku: { msid: `1_${role}`, sid: `1_${role}` } });
const variant = (room: string, over: Record<string, unknown> = {}) => ({ id: `${room}-scandi`, room_id: room, style: "scandi", style_id: "scandi", title: "scandi",
  items: [item("диван", 100), item("стол", 300)], decor: [], cams: cams(10), room_size: { w: 400, d: 300 }, ...over });
const geo = { w: 400, d: 300, title: "Комната", openings: [], radiators: [] };
const pRoom = (id: string, kind: string, areaM2: number, x: number) => ({ id, src_id: `s-${id}`, name: id, kind, areaM2, bbox: { x, y: 0, w: 400, d: 300 }, contour: [], flags: [] });
const ROOMS = [["bedroom-1", "bedroom", 12], ["living", "living", 20], ["study", "cabinet", 6], ["kitchen-1", "kitchen", 9], ["bedroom-2", "bedroom", 15], ["bad-1", "bedroom", 8], ["bad-2", "bedroom", 7]] as const;

/** Тур с мебелью: гостиная, 2 спальни, кабинет (прочий вид), кухня без права на фото, спальня без мебели, спальня без ракурсов. `moved` — сдвиг дивана в спальне 1 (правка комнаты). */
function bundle(id: string, moved = 0): string {
  return JSON.stringify({
    trial: { job_id: id, panels: [{ id: "p0", title: "", rooms: ROOMS.map(([r, k, a], i) => pRoom(r, k, a, i * 400)), openings: [] }] },
    room: geo, rooms_geo: Object.fromEntries(ROOMS.map(([r]) => [r, geo])), feeds: {}, rules: {}, quiz: { questions: [{ id: "style" }] },
    apartment_rooms: ROOMS.map(([r, kind]) => ({ id: r, kind, furniture_state: "ready", photo_ok: kind !== "kitchen" })),
    variants: ROOMS.filter(([, k]) => k !== "kitchen").map(([r]) => variant(r,
      r === "bad-1" ? { items: [] } : r === "bad-2" ? { cams: [] } : r === "bedroom-1" ? { items: [item("диван", 100 + moved), item("стол", 300)] } : {})),
  });
}

type Lib = { fa: typeof import("@/lib/trial/foto-actual"); db: typeof import("@/lib/db") };
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
const jid = (s: string) => P + s.padEnd(17, "x");

async function job(id: string, json: string, version = 1) {
  await pg`insert into trial_jobs (id, status, input_mime, input_bytes, listing_text, bundle_version, bundle_hash, result_version, result_expires_at, started_at, finished_at)
    values (${id}, 'done', 'image/png', 10, 'x', ${version}, ${sha(json)}, ${version}, now() + interval '30 days', now() - interval '1 minute', now())
    on conflict (id) do update set bundle_version = ${version}, bundle_hash = ${sha(json)}, result_version = ${version}`;
}
const sync = (id: string, json: string, version: number, cause?: "edit") => L.db.db().transaction((tx) => L.fa.syncSceneSigs(tx, { jobId: id, version, json, cause }));
const states = async (id: string) => Object.fromEntries((await pg`select room_id, state, code, scene_sig, photo_sig from trial_room_foto where job_id = ${id}`).map((r) => [r.room_id, r]));
const report = (id: string, json: string, rooms: Parameters<typeof L.fa.applyWorkerFotoStatus>[0]["rooms"]) =>
  L.fa.applyWorkerFotoStatus({ id, bundleSha: sha(json), rooms }, async () => json);

describe.skipIf(!URL)("фото комнат: серверное состояние (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = { fa: await import("@/lib/trial/foto-actual"), db: await import("@/lib/db") };
  }, TRIAL_DB_LOCK_WAIT_MS);
  const clean = async () => { await pg`delete from trial_jobs where id like ${P + "%"}`; };    // trial_room_foto уходит каскадом
  beforeEach(clean);
  afterAll(async () => { if (dbLock) await clean(); await pg?.end(); await dbLock?.release(); });

  it("первая версия: запись на каждую подходящую комнату (в т.ч. кабинет — «все пригодные»), гостиная первой; нет мебели/ракурсов — отказ с кодом; кухня без права — записи нет", async () => {
    const id = jid("a"), json = bundle(id);
    await job(id, json);
    const r = await sync(id, json, 1);
    const s = await states(id);
    expect(Object.keys(s).sort()).toEqual(["bad-1", "bad-2", "bedroom-1", "bedroom-2", "living", "study"]);
    for (const room of ["living", "bedroom-1", "bedroom-2", "study"]) expect([room, s[room]!.state, s[room]!.scene_sig !== null]).toEqual([room, "none", true]);
    expect([s["bad-1"]!.state, s["bad-1"]!.code]).toEqual(["failed", "no_furniture"]);
    expect([s["bad-2"]!.state, s["bad-2"]!.code]).toEqual(["failed", "no_cams"]);
    expect(r.rooms).toBe(6);
    expect(r.changed).toEqual([]);
  });

  it("повтор той же версии ничего не меняет; правка ОДНОЙ комнаты: у неё ready → stale, у остальных кадр остаётся (пересчёта нет)", async () => {
    const id = jid("b"), v1 = bundle(id);
    await job(id, v1);
    await sync(id, v1, 1);
    const ready = await report(id, v1, ["living", "bedroom-1", "bedroom-2", "study"].map((room) => ({ room, state: "queued" as const, reused: true, frameKeys: [`k-${room}`] })));
    expect(ready).toEqual({ applied: true, rooms: 4 });
    let s = await states(id);
    for (const room of ["living", "bedroom-1", "bedroom-2", "study"]) expect([s[room]!.state, s[room]!.photo_sig]).toEqual(["ready", s[room]!.scene_sig]);
    const again = await sync(id, v1, 1);
    expect(again.changed).toEqual([]);
    expect(again.reused.sort()).toEqual(["bedroom-1", "bedroom-2", "living", "study"]);
    const v2 = bundle(id, 30);                                     // сдвинули диван в спальне 1
    await job(id, v2, 2);
    const r2 = await sync(id, v2, 2, "edit");
    expect(r2.changed).toEqual(["bedroom-1"]);
    expect(r2.reused.sort()).toEqual(["bedroom-2", "living", "study"]);
    s = await states(id);
    expect(s["bedroom-1"]!.state).toBe("stale");
    expect(s["bedroom-1"]!.photo_sig).not.toBe(s["bedroom-1"]!.scene_sig);   // «ready» при несовпадении подписей невозможен
    for (const room of ["living", "bedroom-2", "study"]) expect(s[room]!.state).toBe("ready");
  });

  it("комната без прежнего кадра после правки — none, не stale; повторная правка stale-комнаты оставляет stale", async () => {
    const id = jid("c"), v1 = bundle(id);
    await job(id, v1);
    await sync(id, v1, 1);
    const v2 = bundle(id, 30);
    await job(id, v2, 2);
    await sync(id, v2, 2);
    expect((await states(id))["bedroom-1"]!.state).toBe("none");
    await report(id, v2, [{ room: "bedroom-1", state: "queued", reused: true }]);
    const v3 = bundle(id, 60), v4 = bundle(id, 90);
    await job(id, v3, 3); await sync(id, v3, 3);
    await job(id, v4, 4); await sync(id, v4, 4);
    expect((await states(id))["bedroom-1"]!.state).toBe("stale");
  });

  it("отчёт воркера: чужая (старая) версия не применяется; queued → queued; отказ — код из словаря, неизвестный код — unknown; сбой считает попытки; нет задания — no_job", async () => {
    const id = jid("d"), v1 = bundle(id), v2 = bundle(id, 30);
    await job(id, v1);
    await sync(id, v1, 1);
    await job(id, v2, 2);
    expect(await L.fa.applyWorkerFotoStatus({ id, bundleSha: sha(v1), rooms: [{ room: "living", state: "queued" }] }, async () => v2)).toEqual({ applied: false, reason: "old_version" });
    expect((await L.fa.applyWorkerFotoStatus({ id: jid("net"), bundleSha: sha(v2), rooms: [] }, async () => v2))).toEqual({ applied: false, reason: "no_job" });
    // версия 2 ещё не пересчитана: ручка пересчитывает сама (работает и до вставки orderRoomPhotos в публикацию)
    const ok = await report(id, v2, [{ room: "living", state: "queued", frameKeys: ["fk1"] }, { room: "bedroom-1", state: "refused", code: "camera_view" },
      { room: "bedroom-2", state: "refused", code: "что-то-новое" }, { room: "study", state: "failed", code: "render_failed" }]);
    expect(ok).toEqual({ applied: true, rooms: 4 });
    const s = await states(id);
    expect([s.living!.state, s["bedroom-1"]!.state, s["bedroom-1"]!.code, s["bedroom-2"]!.code, s.study!.state]).toEqual(["queued", "failed", "camera_view", "unknown", "failed"]);
    const [t] = await pg`select tries, frame_key from trial_room_foto where job_id = ${id} and room_id = 'study'`;
    expect(t!.tries).toBe(1);
    const [l] = await pg`select frame_key, ordered_at from trial_room_foto where job_id = ${id} and room_id = 'living'`;
    expect([l!.frame_key, l!.ordered_at !== null]).toEqual(["fk1", true]);
  });

  it("переснятая после правки комната: queued с reused=false у ready — снова queued (прежний кадр не показываем); queued без проверки кэша готовое не трогает", async () => {
    const id = jid("e"), v1 = bundle(id);
    await job(id, v1);
    await sync(id, v1, 1);
    await report(id, v1, [{ room: "living", state: "queued", reused: true }]);
    await report(id, v1, [{ room: "living", state: "queued" }]);
    expect((await states(id)).living!.state).toBe("ready");
    await report(id, v1, [{ room: "living", state: "queued", reused: false }]);
    expect((await states(id)).living!.state).toBe("queued");
  });

  it("«готово» — по ответу сервиса кадров (запись в базе, photo_sig = scene_sig); stale из ответа не воскрешается; покупателю только ready; нет записей — пусто", async () => {
    const id = jid("f"), v1 = bundle(id);
    await job(id, v1);
    expect(await L.fa.roomPhotoStates(id, null)).toEqual([]);
    await sync(id, v1, 1);
    await report(id, v1, [{ room: "living", state: "queued" }, { room: "bedroom-1", state: "queued" }, { room: "bedroom-2", state: "queued" }, { room: "study", state: "queued", reused: true }]);
    await pg`update trial_room_foto set state = 'stale', photo_sig = 'old' where job_id = ${id} and room_id = 'study'`;
    const tour = { total: 3, ready: 1, rooms: [
      { room: "living", state: "ready" as const, code: "", ru: "", en: "", no_model: [] },
      { room: "bedroom-1", state: "waiting" as const, code: "", ru: "", en: "", no_model: [] },
      { room: "bedroom-2", state: "refused" as const, code: "camera_near_furniture", ru: "", en: "", no_model: ["Диван X"] },
      { room: "study", state: "ready" as const, code: "", ru: "", en: "", no_model: [] },
    ] };
    const out = await L.fa.roomPhotoStates(id, tour);
    const by = Object.fromEntries(out.map((r) => [r.room, r]));
    expect([by.living!.state, by["bedroom-1"]!.state, by["bedroom-2"]!.state, by.study!.state]).toEqual(["ready", "shooting", "failed", "stale"]);
    expect(by["bedroom-2"]!.code).toBe("camera_near_furniture");
    expect(by["bedroom-2"]!.ru).toContain("вплотную к мебели");
    expect(by["bedroom-2"]!.noModel).toEqual(["Диван X"]);
    expect(by.study!.stale).toBe(true);
    expect(L.fa.buyerRooms(out)).toEqual([{ room: "living" }]);
    const s = await states(id);
    expect(s.living!.photo_sig).toBe(s.living!.scene_sig);          // «готово» записано в базу
  });

  it("orderRoomPhotos: битые данные версии — не падает (badBundle), публикацию не ломает", async () => {
    const id = jid("g");
    await job(id, "{}");
    const r = await L.db.db().transaction((tx) => L.fa.orderRoomPhotos(tx, { jobId: id, version: 1, json: "не json" }));
    expect(r).toMatchObject({ badBundle: true, rooms: 0 });
  });
});
