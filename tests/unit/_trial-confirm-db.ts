import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import type postgresT from "postgres";
import type { TrialReparseMap } from "@/contracts/trial-bundle";

import { bundleOf } from "./_trial-bundle-db";
import { sampleResult } from "./_trial-helpers";

// «Подтвердить планировку» на НАСТОЯЩЕЙ Postgres (план trial-confirm-plan-01 § «Тесты»; T-20261111-16): миграция 032 повторяется и не
// подтверждает черновики повторно; черновик не ставит пересборку, не тратит суточный лимит и не попадает в claim ни одного вида; кнопка —
// ровно одна пересборка `edit` (и пустая), повтор `request_id` — тот же ответ, конкурирующая — `busy`, устаревшая — `stale`; публикация
// помечает построенными только правки своей пересборки (черновик, пришедший во время сборки, остаётся черновиком); галочки «размеры верны»
// → `dimsOk` в claim; ход по комнатам с оценкой времени, пульс воркера, замеры на публикации; `GET edits` / `GET rebuild-status`;
// черновики проёмов; лимит черновиков; «перечитать» с черновиками и снятый неподтверждённым черновиком свой проём (T-16/2). Подключается внутрь `describe` trial-claim.test.ts (тот чистит таблицы перед каждым тестом).

type Ctx = {
  pg: ReturnType<typeof postgresT>;
  repo: typeof import("@/lib/trial/repo-worker");
  seed: () => Promise<{ id: string }>;
  dir: string;
  token: string;
};

const KEY = "C".repeat(22);
const sha = (s: string) => createHash("sha256").update(s).digest("hex");
const PIN = async (): Promise<"exists"> => "exists";
const room = (id: string, src: string, x: number, kind: string) =>
  ({ id, src_id: src, name: id.toUpperCase(), kind, areaM2: 12, bbox: { x, y: 0, w: 400, d: 300 }, contour: [], flags: [] });
/** Гостиная (фото можно) и две спальни (у второй фото нельзя — масштаб не подтверждён), дверь между гостиной и спальнёй. */
const planBundle = (id: string, rev = 1) => JSON.stringify(bundleOf(id, {
  rev,
  apartment_rooms: [{ id: "living", titleRu: "Гостиная", furniture_state: "ready", photo_ok: true },
    { id: "bedroom-1", titleRu: "Спальня 1", furniture_state: "ready", photo_ok: true },
    { id: "bedroom-2", titleRu: "Спальня 2", furniture_state: "awaiting_check", photo_ok: false }],
  trial: { job_id: id, panels: [{ id: "p0", title: "", rooms: [room("living", "r1", 0, "living"), room("bedroom-1", "r2", 400, "bedroom"),
    room("bedroom-2", "r3", 800, "bedroom")],
  openings: [{ kind: "door", c: [400, 150], widthCm: 80, exterior: false }] }] },
}));

/** Версия режима 2 с мебелью (`opus_mebel_tur.py`): значки на плане, всё собрано; у второй спальни честный отказ — он тоже окончательный. */
const furnishedBundle = (id: string) => JSON.stringify(bundleOf(id, {
  rev: 1,
  apartment_rooms: [{ id: "living", titleRu: "Гостиная", furniture_state: "ready", photo_ok: false },
    { id: "bedroom-1", titleRu: "Спальня 1", furniture_state: "ready", photo_ok: false },
    { id: "bedroom-2", titleRu: "Спальня 2", furniture_state: "refused", furniture_text: "Не удалось подобрать мебель для этой комнаты.", photo_ok: false }],
  trial: { job_id: id, complete: true, mebel_znachki: true, panels: [{ id: "p0", title: "", rooms: [room("living", "r1", 0, "living"),
    room("bedroom-1", "r2", 400, "bedroom"), room("bedroom-2", "r3", 800, "bedroom")], openings: [] }] },
}));

export function confirmDbTests(c: () => Ctx): void {
  describe("«Подтвердить планировку»", () => {
    const W = () => import("@/lib/trial/repo-rebuild-worker");
    const doneJob = async (bundle: (id: string) => string = planBundle) => {
      const { id } = await c().seed();
      const a = (await c().repo.claim(`w-${id}`))!;
      const f = { id, attempt: a.attempt, leaseToken: a.leaseToken };
      const { publishBundle } = await import("@/lib/trial/repo-bundle");
      await publishBundle(f, bundle(id), sha(bundle(id)), c().dir, PIN);
      await c().repo.acceptResult(f, JSON.stringify(sampleResult()), "r".repeat(64));
      const { editKeyHash } = await import("@/lib/trial/edit-key");
      await c().pg`update trial_jobs set edit_key_hash = ${editKeyHash(KEY)} where id = ${id}`;
      return id;
    };
    const post = async (route: "room-edit" | "opening-edit" | "confirm", id: string, b: Record<string, unknown>) => {
      const mod = route === "room-edit" ? await import("@/app/api/trial/[id]/room-edit/route")
        : route === "opening-edit" ? await import("@/app/api/trial/[id]/opening-edit/route") : await import("@/app/api/trial/[id]/confirm/route");
      const r = await mod.POST(new Request(`http://app/api/trial/${id}/${route}`, { method: "POST", body: JSON.stringify(b) }),
        { params: Promise.resolve({ id }) });
      return { status: r.status, body: (await r.json()) as Record<string, unknown> };
    };
    const get = async (route: "edits" | "rebuild-status", id: string, k = KEY) => {
      const mod = route === "edits" ? await import("@/app/api/trial/[id]/edits/route") : await import("@/app/api/trial/[id]/rebuild-status/route");
      const r = await mod.GET(new Request(`http://app/api/trial/${id}/${route}?k=${k}`), { params: Promise.resolve({ id }) });
      return { status: r.status, body: (await r.json()) as Record<string, unknown> };
    };
    let n = 0;
    const rq = () => `req-${String(++n).padStart(8, "0")}`;
    const draft = (over: Record<string, unknown> = {}) => ({ k: KEY, request_id: rq(), base_version: 1, room: "bedroom-1", name: "Спальня 1",
      w_cm: 460, d_cm: 345, draft: true, ...over });
    const confirm = (over: Record<string, unknown> = {}) => ({ k: KEY, request_id: rq(), base_version: 1, rooms_ok: [], ...over });
    const edits = (id: string) => c().pg`select room_key, w_cm, d_cm, built, confirmed_at is not null as confirmed, draft, rebuild_id, dims_ok
      from trial_room_edits where job_id = ${id} order by room_key`;
    const rebuilds = (id: string) => c().pg`select id, kind, status from trial_rebuilds where job_id = ${id} order by created_at`;
    const lease = (g: { id: string; attempt: number; leaseToken: string }, id: string) => ({ id: g.id, attempt: g.attempt, leaseToken: g.leaseToken, jobId: id });

    it("миграция 032: прежние правки подтверждены; повтор файла черновик не подтверждает", async () => {
      const id = await doneJob();
      const file = path.join(process.cwd(), "db/init/032-trial-plan-confirm.sql");
      // как на проде до 032: колонок нет, строка правки старого пути
      await c().pg.unsafe(`alter table trial_room_edits drop column confirmed_at, drop column rebuild_id, drop column draft, drop column dims_ok;
        alter table trial_opening_edits drop column confirmed_at, drop column rebuild_id, drop column draft; alter table trial_rebuilds drop column progress;`);
      await c().pg`insert into trial_room_edits (job_id, room_key, panel, src_id, anchor, name, kind, built, request_id)
        values (${id}, 'p0|r1', 'p0', 'r1', '{"x":0.1,"y":0.5}', 'Гостиная', 'living', true, 'legacy-0001')`;
      await c().pg.unsafe(await fs.readFile(file, "utf8"));
      expect(await edits(id)).toMatchObject([{ room_key: "p0|r1", confirmed: true, dims_ok: false }]);
      expect(await post("room-edit", id, draft())).toMatchObject({ status: 200, body: { ok: true, draft: true, edit: null } });
      await c().pg.unsafe(await fs.readFile(file, "utf8"));
      expect((await edits(id))[1]).toMatchObject({ room_key: "p0|r2", confirmed: false });
    });

    it("3 черновика подряд: ни одной пересборки, лимит суток не тратится; ни один вид claim черновик не берёт", async () => {
      const id = await doneJob();
      expect(await post("room-edit", id, draft())).toMatchObject({ status: 200, body: { draft: true } });
      expect(await post("room-edit", id, draft({ room: "bedroom-2", name: "Кабинет" }))).toMatchObject({ status: 200 });
      expect(await post("room-edit", id, draft({ w_cm: 470 }))).toMatchObject({ status: 200 });   // та же комната — та же строка
      expect(await rebuilds(id)).toEqual([]);
      expect(await edits(id)).toHaveLength(2);
      const w = await W();
      for (const kind of ["furnish", "listing", "reparse", "edit"]) {
        await c().pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, kind, listing_text)
          values (${`rb-${kind}`}, ${id}, ${`rq-${kind}-0001`}, '["*"]', 1, ${kind}, ${kind === "listing" ? "4 x 3" : null})`;
        const got = (await w.claimRebuild("w1", { listing: true, edit: true, reparse: true }))!;
        expect(got, kind).toMatchObject({ kind, edits: [], openingEdits: [] });
        await c().pg`update trial_rebuilds set status = 'done' where id = ${got.id}`;
      }
    });

    it("кнопка: ровно одна пересборка, черновики подтверждены под неё; повтор — тот же ответ; вторая — busy; устарела — stale", async () => {
      const id = await doneJob();
      await post("room-edit", id, draft());
      expect(await post("confirm", id, confirm({ base_version: 2 }))).toMatchObject({ status: 409, body: { error: "stale", version: 1 } });
      const b = confirm();
      const r = await post("confirm", id, b);
      expect(r).toMatchObject({ status: 202, body: { ok: true, repeated: false, rebuild: { status: "queued" }, confirmed: { rooms: 1, openings: 0 } } });
      const rid = (r.body.rebuild as { id: string }).id;
      expect(await rebuilds(id)).toEqual([{ id: rid, kind: "edit", status: "queued" }]);
      expect(await edits(id)).toMatchObject([{ room_key: "p0|r2", w_cm: 460, confirmed: true, built: false, rebuild_id: rid }]);
      expect(await post("confirm", id, b)).toMatchObject({ status: 202, body: { repeated: true, rebuild: { id: rid }, confirmed: { rooms: 1 } } });
      expect(await post("confirm", id, confirm())).toMatchObject({ status: 409, body: { error: "busy" } });
      expect(await rebuilds(id)).toHaveLength(1);
      const got = (await (await W()).claimRebuild("w1", { edit: true }))!;
      expect(got).toMatchObject({ kind: "edit", confirm: true, edits: [{ srcId: "r2", wCm: 460, built: false, dimsOk: false }] });
    });

    it("«Всё верно» над версией с мебелью (фоновая сборка 3D): строка подтверждения закрыта сразу, воркер её не берёт, версия та же, ворота открыты", async () => {
      const id = await doneJob(furnishedBundle);
      const b = confirm();
      const r = await post("confirm", id, b);
      expect(r).toMatchObject({ status: 202, body: { ok: true, repeated: false, rebuild: { status: "done" }, confirmed: { rooms: 0, openings: 0 } } });
      expect(await rebuilds(id)).toEqual([{ id: (r.body.rebuild as { id: string }).id, kind: "edit", status: "done" }]);
      expect(await c().pg`select result_version, bundle_hash is not null as h, finished_at is not null as f, progress->>'confirm' as c, progress->>'instant' as i
        from trial_rebuilds where job_id = ${id}`).toMatchObject([{ result_version: 1, h: true, f: true, c: "true", i: "true" }]);
      expect(await post("confirm", id, b)).toMatchObject({ status: 202, body: { repeated: true, rebuild: r.body.rebuild } });   // повтор — тот же ответ
      expect(await (await W()).claimRebuild("w1", { edit: true, listing: true, reparse: true })).toBeNull();
      // признак ворот покупателя (`buyer-gate.ts:CONFIRMED_SQL`): строка kind 'edit' с progress.confirm
      expect(await c().pg`select count(*)::int as n from trial_rebuilds r where r.job_id = ${id} and r.kind = 'edit' and r.progress @> '{"confirm": true}'::jsonb`)
        .toEqual([{ n: 1 }]);
      expect(await c().pg`select bundle_version from trial_jobs where id = ${id}`).toEqual([{ bundle_version: 1 }]);
    });

    it("Ф2б: версия, от которой считает пересборка, — воркеру только под её арендой (ракурсы неправленых комнат переносятся из неё)", async () => {
      const id = await doneJob(furnishedBundle);
      await post("room-edit", id, draft());
      await post("confirm", id, confirm());
      const { GET } = await import("@/app/api/trial/worker/rebuild/[id]/base/route");
      const base = (l: { id: string; attempt: number; leaseToken: string }, auth = true) => GET(new Request("http://app/x", { headers: {
        ...(auth ? { authorization: `Bearer ${c().token}` } : {}), "x-trial-attempt": String(l.attempt), "x-trial-lease": l.leaseToken } }),
      { params: Promise.resolve({ id: l.id }) });
      const [row] = await rebuilds(id);
      expect((await base({ id: row!.id as string, attempt: 1, leaseToken: "Z".repeat(32) })).status).toBe(409);      // ещё в очереди — аренды нет
      const got = (await (await W()).claimRebuild("w1", { edit: true }))!;
      const lease = { id: got.id, attempt: got.attempt, leaseToken: got.leaseToken };
      expect((await base(lease, false)).status).toBe(401);
      expect((await base({ ...lease, leaseToken: "Z".repeat(32) })).status).toBe(409);
      expect((await base({ ...lease, id: "bad id" })).status).toBe(400);
      const ok = await base(lease);
      expect(ok.status).toBe(200);
      expect(ok.headers.get("x-trial-base-version")).toBe("1");
      expect(await ok.text()).toBe(furnishedBundle(id));
      await fs.rename(path.join(c().dir, id, "bundle-1.json"), path.join(c().dir, id, "bundle-1.json.gone"));
      expect((await base(lease)).status).toBe(410);                                                                   // файла версии нет — воркер считает всё заново
    });

    it("«Всё верно» над версией с мебелью, но с правкой комнаты — прежний путь: очередь и пересборка", async () => {
      const id = await doneJob(furnishedBundle);
      await post("room-edit", id, draft());
      const r = await post("confirm", id, confirm());
      expect(r).toMatchObject({ status: 202, body: { rebuild: { status: "queued" }, confirmed: { rooms: 1 } } });
      expect(await rebuilds(id)).toMatchObject([{ status: "queued" }]);
    });

    it("«Всё верно» над версией «стены» (комната ждёт подтверждения) и над версией без значков — тоже очередь, как раньше", async () => {
      const walls = (id: string) => JSON.stringify({ ...JSON.parse(furnishedBundle(id)), apartment_rooms: [
        { id: "living", titleRu: "Гостиная", furniture_state: "awaiting_confirm", photo_ok: false },
        { id: "bedroom-1", titleRu: "Спальня 1", furniture_state: "awaiting_confirm", photo_ok: false }] });
      const old = (id: string) => { const b = JSON.parse(furnishedBundle(id)); delete b.trial.mebel_znachki; return JSON.stringify(b); };
      for (const make of [walls, old]) {
        const id = await doneJob(make);
        expect(await post("confirm", id, confirm())).toMatchObject({ status: 202, body: { rebuild: { status: "queued" } } });
      }
    });

    it("пустое подтверждение — тоже одна пересборка (пересчёт фото-права); повтор — тот же ответ", async () => {
      const id = await doneJob();
      const b = confirm();
      const r = await post("confirm", id, b);
      expect(r).toMatchObject({ status: 202, body: { confirmed: { rooms: 0, openings: 0 } } });
      expect(await post("confirm", id, b)).toMatchObject({ status: 202, body: { repeated: true, rebuild: r.body.rebuild } });
      expect(await rebuilds(id)).toHaveLength(1);
      expect((await get("rebuild-status", id)).body).toMatchObject({ rebuild: { status: "queued", total: 0, done: 0, etaS: expect.any(Number) } });
    });

    it("подтверждение при идущей фоновой сборке (задание running, бандл стен опубликован): принято всегда, очередь доживает до done и стартует после", async () => {
      const id = await doneJob();
      await c().pg`update trial_jobs set status = 'running' where id = ${id}`;
      const b = confirm();
      const r = await post("confirm", id, b);
      expect(r).toMatchObject({ status: 202, body: { ok: true, repeated: false, rebuild: { status: "queued" } } });
      const rid = (r.body.rebuild as { id: string }).id;
      expect(await post("confirm", id, b)).toMatchObject({ status: 202, body: { repeated: true, rebuild: { id: rid } } });
      expect(await c().pg`select count(*)::int as n from trial_rebuilds r where r.job_id = ${id} and r.kind = 'edit' and r.progress @> '{"confirm": true}'::jsonb`)
        .toEqual([{ n: 1 }]);                                                                  // ворота покупателя открыты
      const w = await W();
      await w.exhaustRebuilds();                                                               // сторож не снимает очередь как stale
      expect(await rebuilds(id)).toEqual([{ id: rid, kind: "edit", status: "queued" }]);
      expect(await w.claimRebuild("w1", { edit: true })).toBeNull();                           // пока сборка идёт — не стартует
      await c().pg`update trial_jobs set status = 'done' where id = ${id}`;
      expect(await w.claimRebuild("w1", { edit: true })).toMatchObject({ id: rid, kind: "edit", confirm: true });
    });

    it("цепочка: running + стены → подтверждение в очереди → фон собрал мебель (версия +1) → done → воркер берёт подтверждение, оно доходит до done, не stale", async () => {
      const id = await doneJob();
      await c().pg`update trial_jobs set status = 'running' where id = ${id}`;
      const r = await post("confirm", id, confirm({ rooms_ok: ["living"] }));
      expect(r).toMatchObject({ status: 202, body: { rebuild: { status: "queued" } } });
      const rid = (r.body.rebuild as { id: string }).id;
      const w = await W();
      await w.exhaustRebuilds();
      // фоновая сборка опубликовала версию 2 (мебель) и закрыла задание
      const v2 = furnishedBundle(id);
      await fs.writeFile(path.join(c().dir, id, "bundle-2.json"), v2);
      await c().pg`update trial_jobs set status = 'done', bundle_version = 2, result_version = 2, bundle_hash = ${sha(v2)} where id = ${id}`;
      const g = (await w.claimRebuild("w1", { edit: true }))!;
      expect(g).toMatchObject({ id: rid, kind: "edit", confirm: true, baseVersion: 2 });
      expect(await c().pg`select base_version from trial_rebuilds where id = ${rid}`).toEqual([{ base_version: 2 }]);
      const out = JSON.stringify(bundleOf(id, { rev: 3, tag: "after-confirm" }));
      expect(await w.publishRebuild(lease(g, id), out, sha(out), c().dir, PIN)).toMatchObject({ version: 3, repeated: false });
      expect(await rebuilds(id)).toEqual([{ id: rid, kind: "edit", status: "done" }]);
      expect(await c().pg`select bundle_version from trial_jobs where id = ${id}`).toEqual([{ bundle_version: 3 }]);
    });

    it("подтверждение: задание ещё не опубликовало план (нет бандла) или упало — по-прежнему not_ready", async () => {
      const id = await doneJob();
      await c().pg`update trial_jobs set status = 'running' where id = ${id}`;
      await fs.rename(path.join(c().dir, id, "bundle-1.json"), path.join(c().dir, id, "bundle-1.json.gone"));
      expect(await post("confirm", id, confirm())).toMatchObject({ status: 409, body: { error: "not_ready" } });
      await c().pg`update trial_jobs set status = 'failed' where id = ${id}`;
      expect(await post("confirm", id, confirm())).toMatchObject({ status: 409, body: { error: "not_ready" } });
      expect(await rebuilds(id)).toEqual([]);
    });

    it("путь Этажей (TRIAL_READER=etazhi): правки комнат и проёмов агента открыты (S1), «Подтвердить» — одна пересборка с confirm и правками; «Обустроить» — 409 reader_etazhi", async () => {
      const id = await doneJob();
      const was = process.env.TRIAL_READER;
      try {
        process.env.TRIAL_READER = "etazhi";
        expect(await post("room-edit", id, draft())).toMatchObject({ status: 200, body: { ok: true, draft: true, edit: null } });
        const ops = (o: Record<string, unknown>) => ({ k: KEY, request_id: rq(), base_version: 1, panel: "p0", draft: true,
          ops: [{ key: "s0", kind: "door", c: [400, 150], w_cm: 80, removed: false, ...o }] });
        expect(await post("opening-edit", id, ops({ w_cm: 200 }))).toMatchObject({ status: 422, body: { error: "door_width" } });
        expect(await post("opening-edit", id, ops({ kind: "opening", w_cm: 200 }))).toMatchObject({ status: 200, body: { draft: true } });
        expect(await rebuilds(id)).toEqual([]);                                 // черновики — без пересборки
        const rebuild = await import("@/app/api/trial/[id]/rebuild/route");     // прочие пересборки агента на этом пути закрыты
        const rr = await rebuild.POST(new Request(`http://app/api/trial/${id}/rebuild`, { method: "POST", body: "{}" }), { params: Promise.resolve({ id }) });
        expect(rr.status).toBe(409);
        expect(((await rr.json()) as { error: string }).error).toBe("reader_etazhi");
        const r = await post("confirm", id, confirm());
        expect(r).toMatchObject({ status: 202, body: { ok: true, repeated: false, rebuild: { status: "queued" }, confirmed: { rooms: 1, openings: 1 } } });
        expect(await rebuilds(id)).toEqual([{ id: (r.body.rebuild as { id: string }).id, kind: "edit", status: "queued" }]);
        expect((await (await W()).claimRebuild("w1", { edit: true }))!).toMatchObject({ kind: "edit", confirm: true,
          edits: [{ srcId: "r2", wCm: 460, dCm: 345 }], openingEdits: [{ panel: "p0", key: "s0", kind: "opening", widthCm: 200 }] });
      } finally { if (was === undefined) delete process.env.TRIAL_READER; else process.env.TRIAL_READER = was; }
    });

    // T-20261112-40 (план trial-buyer-gate-01): ссылка покупателя закрыта до подтверждения — и тур, и API данных; ключ агента проходит
    it("ворота покупателя: до кнопки без ключа — 403 (тур, result, bundle), с ключом — открыто; после кнопки — открыто всем", async () => {
      const id = await doneJob();
      const { tourAccess } = await import("@/lib/trial/buyer-gate");
      const tour = await import("@/app/try/[id]/tour/[[...path]]/route");
      const res = await import("@/app/api/trial/[id]/result/route");
      const bun = await import("@/app/api/trial/[id]/bundle/route");
      const at = (u: string) => new Request(`http://app${u}`, { headers: { "x-forwarded-for": `10.40.${n % 250}.${++n % 250}` } });
      const page = async (q = "") => (await tour.GET(at(`/try/${id}/tour${q}`), { params: Promise.resolve({ id, path: [] }) })).status;
      const data = async (q = "") => (await tour.GET(at(`/try/${id}/tour/demo-data.json${q}`),
        { params: Promise.resolve({ id, path: ["demo-data.json"] }) })).status;
      const api = async (m: typeof res | typeof bun, q = "") => (await m.GET(at(`/api/trial/${id}/x${q}`), { params: Promise.resolve({ id }) })).status;
      expect(await tourAccess(id)).toEqual({ keyHash: expect.stringMatching(/^[0-9a-f]{64}$/), confirmed: false });
      expect(await page()).toBe(403);
      expect(await data()).toBe(403);
      expect(await api(res)).toBe(403);
      expect(await api(bun)).toBe(403);
      expect(await page(`?k=${"D".repeat(22)}`)).toBe(403);           // чужой ключ
      expect(await page(`?k=${KEY}`)).not.toBe(403);
      expect(await data(`?k=${KEY}`)).not.toBe(403);
      expect(await api(res, `?k=${KEY}`)).toBe(200);
      expect(await api(bun, `?k=${KEY}`)).not.toBe(403);
      // черновик правки — ещё не подтверждение
      expect((await post("room-edit", id, draft())).status).toBeLessThan(300);
      expect((await tourAccess(id))?.confirmed).toBe(false);
      expect(await post("confirm", id, confirm())).toMatchObject({ status: 202 });
      expect((await tourAccess(id))?.confirmed).toBe(true);           // сразу с нажатия, пересборка ещё в очереди
      expect(await page()).not.toBe(403);
      expect(await data()).not.toBe(403);
      expect(await api(res)).toBe(200);
      expect(await api(bun)).not.toBe(403);
      // задание без ключа (старое): подтвердить некому — открыто
      const { id: old } = await c().seed();
      expect(await tourAccess(old)).toEqual({ keyHash: null, confirmed: false });
    });

    it("публикация не теряет правку, пришедшую во время пересборки: она остаётся черновиком, свои — built", async () => {
      const id = await doneJob();
      await post("room-edit", id, draft());
      await post("confirm", id, confirm());
      const w = await W();
      const g = (await w.claimRebuild("w1", { edit: true }))!;
      // во время сборки: черновик той же комнаты (у подтверждённой строки — в `draft`) и новой комнаты
      expect(await post("room-edit", id, draft({ w_cm: 500 }))).toMatchObject({ status: 200, body: { draft: true } });
      expect(await post("room-edit", id, draft({ room: "living", name: "Зал" }))).toMatchObject({ status: 200 });
      const out = JSON.stringify(bundleOf(id, { tag: "built" }));
      expect(await w.publishRebuild(lease(g, id), out, sha(out), c().dir, PIN)).toMatchObject({ repeated: false });
      const e = await edits(id);
      expect(e.find((x) => x.room_key === "p0|r2")).toMatchObject({ w_cm: 460, built: true, confirmed: true, draft: { w_cm: 500 } });
      expect(e.find((x) => x.room_key === "p0|r1")).toMatchObject({ built: false, confirmed: false });
      expect((await w.editsOf(id)).map((x) => [x.srcId, x.wCm, x.built])).toEqual([["r2", 460, true]]);
    });

    it("старая страница (без `draft`): как раньше — сразу пересборка; правка подтверждена под неё, публикация → built", async () => {
      const id = await doneJob();
      const r = await post("room-edit", id, { ...draft(), draft: undefined });
      expect(r).toMatchObject({ status: 202, body: { edit: { status: "queued" } } });
      expect(await edits(id)).toMatchObject([{ confirmed: true, rebuild_id: (r.body.edit as { id: string }).id, built: false }]);
      const w = await W();
      const g = (await w.claimRebuild("w1", { edit: true }))!;
      expect(g.confirm).toBeUndefined();
      const out = JSON.stringify(bundleOf(id, { tag: "legacy" }));
      await w.publishRebuild(lease(g, id), out, sha(out), c().dir, PIN);
      expect(await edits(id)).toMatchObject([{ built: true }]);
    });

    it("галочки «размеры верны»: новая строка без правки; у комнаты без права на фото — правка пересборки, у прочих — без пересчёта", async () => {
      const id = await doneJob();
      expect(await post("confirm", id, confirm({ rooms_ok: ["kitchen-9"] }))).toMatchObject({ status: 422, body: { error: "bad_rooms" } });
      const r = await post("confirm", id, confirm({ rooms_ok: ["bedroom-1", "bedroom-2"] }));
      const rid = (r.body.rebuild as { id: string }).id;
      expect(await edits(id)).toMatchObject([
        { room_key: "p0|r2", w_cm: null, dims_ok: true, built: true, confirmed: true },
        { room_key: "p0|r3", w_cm: null, dims_ok: true, built: false, rebuild_id: rid }]);
      expect((await get("rebuild-status", id)).body).toMatchObject({ rebuild: { rooms: { "bedroom-2": "queued" }, total: 1 } });
      const got = (await (await W()).claimRebuild("w1", { edit: true }))!;
      expect(got.edits?.map((e) => [e.srcId, e.dimsOk, e.built])).toEqual([["r2", true, true], ["r3", true, false]]);
      expect((await get("edits", id)).body).toMatchObject({ roomsOk: ["bedroom-1", "bedroom-2"], drafts: 0 });
    });

    it("ход: оценка времени по замерам прошлых пересборок, пульс воркера — комнаты и «N из M», публикация — все готовы + замеры", async () => {
      const id = await doneJob();
      await c().pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, kind, status, finished_at, progress)
        values ('rb-past', ${id}, 'past-00000001', '[]', 1, 'edit', 'done', now(),
          '{"timings": {"v1_s": 10, "living_s": 0, "bedrooms_s": 50, "publish_s": 90}}')`;
      await post("room-edit", id, draft());
      await post("confirm", id, confirm());
      const s0 = (await get("rebuild-status", id)).body.rebuild as Record<string, unknown>;
      // спальня: стены 10 + спальни 50 = 60; всего: 10 + 50 + хвост (90 − 10 − 0 − 50 = 30) = 90 (гостиная не правлена)
      expect(s0).toMatchObject({ status: "queued", rooms: { "bedroom-1": "queued" }, done: 0, total: 1, etaS: 90, roomEtaS: { "bedroom-1": 60 } });
      expect(s0.elapsedS).toEqual(expect.any(Number));
      const w = await W();
      const g = (await w.claimRebuild("w1", { edit: true }))!;
      const { POST: hb } = await import("@/app/api/trial/worker/rebuild/heartbeat/route");
      const beat = await hb(new Request("http://app/x", { method: "POST", headers: { authorization: `Bearer ${c().token}` },
        body: JSON.stringify({ id: g.id, attempt: g.attempt, leaseToken: g.leaseToken, progress: { rooms: { "bedroom-1": "building" }, done: 0, total: 1 } }) }));
      expect(beat.status).toBe(200);
      expect((await get("rebuild-status", id)).body.rebuild).toMatchObject({ status: "running", rooms: { "bedroom-1": "building" }, etaS: 90 });
      const out = planBundle(id, 2);                                 // новая версия — с тем же планом (дальше правим ту же комнату)
      await w.publishRebuild({ ...lease(g, id), timings: { v1_s: 12, bedrooms_s: 40, publish_s: 80 } }, out, sha(out), c().dir, PIN);
      expect((await get("rebuild-status", id)).body.rebuild).toMatchObject({ status: "done", rooms: { "bedroom-1": "ready" }, done: 1, total: 1 });
      // следующая оценка — по свежему замеру этого тура: 12 + 40 + (80 − 12 − 40 = 28) = 80
      const ver = (await get("edits", id)).body.version as number;
      expect(await post("room-edit", id, draft({ base_version: ver, w_cm: 500 }))).toMatchObject({ status: 200 });
      expect(await post("confirm", id, confirm({ base_version: ver }))).toMatchObject({ status: 202 });
      expect((await get("rebuild-status", id)).body.rebuild).toMatchObject({ status: "queued", etaS: 80, roomEtaS: { "bedroom-1": 52 } });
    });

    it("GET edits: черновики поверх плана (новая комната и изменение подтверждённой), чужой ключ — 403; GET rebuild-status без пересборок", async () => {
      const id = await doneJob();
      expect((await get("rebuild-status", id)).body).toEqual({ ok: true, version: 1, rebuild: null });
      await post("room-edit", id, draft());
      await post("opening-edit", id, { k: KEY, request_id: rq(), base_version: 1, panel: "p0", draft: true,
        ops: [{ key: "s0", kind: "door", c: [400, 150], w_cm: 80, removed: true }] });
      const v = (await get("edits", id)).body;
      expect(v).toMatchObject({ ok: true, version: 1, drafts: 2, confirmedAt: null,
        rooms: [{ room: "bedroom-1", srcId: "r2", w_cm: 460, d_cm: 345 }], openings: [{ panel: "p0", key: "s0", removed: true }] });
      expect((await get("edits", id, "X".repeat(22))).status).toBe(403);
      expect((await get("edits", id, "bad")).status).toBe(403);
    });

    it("черновик проёма: без пересборки; вернули как было — черновик снят; новый свой проём, снятый до подтверждения, — строки нет", async () => {
      const id = await doneJob();
      const ops = (o: Record<string, unknown>[]) => ({ k: KEY, request_id: rq(), base_version: 1, panel: "p0", draft: true, ops: o });
      expect(await post("opening-edit", id, ops([{ key: "s0", kind: "door", c: [400, 150], w_cm: 120, removed: false }])))
        .toMatchObject({ status: 200, body: { draft: true } });
      expect(await post("opening-edit", id, ops([{ key: "uNEWWIN01", kind: "window", c: [100, 0], w_cm: 120, removed: false }])))
        .toMatchObject({ status: 200 });
      expect(await rebuilds(id)).toEqual([]);
      expect(await post("opening-edit", id, ops([{ key: "s0", kind: "door", c: [400, 150], w_cm: 80, removed: false },
        { key: "uNEWWIN01", kind: "window", c: [100, 0], w_cm: 120, removed: true }]))).toMatchObject({ status: 200, body: { unchanged: true } });
      expect(await c().pg`select op_key from trial_opening_edits where job_id = ${id}`).toEqual([]);
    });

    const ops = (o: Record<string, unknown>[], over: Record<string, unknown> = {}) =>
      ({ k: KEY, request_id: rq(), base_version: 1, panel: "p0", draft: true, ops: o, ...over });
    const opRows = (id: string) => c().pg`select op_key, c, width_cm, removed, built, confirmed_at is not null as confirmed, draft
      from trial_opening_edits where job_id = ${id} order by op_key`;
    /** «Перечитать» поставлена (как оператор) и взята воркером с reparse. */
    const reparseLeased = async (id: string) => {
      await c().pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, kind)
        values (${`rp-${id}`}, ${id}, ${`reparse-${id.slice(0, 8)}`}, '[]', 1, 'reparse')`;
      return (await (await W()).claimRebuild("w1", { edit: true, reparse: true }))!;
    };

    it("перечитать: черновики едут той же картой, не легшие и пришедшие во время — сняты с причиной в GET edits; после кнопки причин нет", async () => {
      const id = await doneJob();
      // подтверждённые: спальня 1 (p0|r2) и дверь s0; пересборка прошла
      await post("room-edit", id, draft());
      await post("opening-edit", id, ops([{ key: "s0", kind: "door", c: [400, 150], w_cm: 90, removed: false }]));
      await post("confirm", id, confirm());
      await c().pg`update trial_rebuilds set status = 'done' where job_id = ${id}`;
      await c().pg`update trial_room_edits set built = true where job_id = ${id}`;
      await c().pg`update trial_opening_edits set built = true where job_id = ${id}`;
      // черновики: изменение подтверждённых (в `draft`) и новые строки
      await post("room-edit", id, draft({ w_cm: 500 }));
      await post("opening-edit", id, ops([{ key: "s0", kind: "door", c: [400, 150], w_cm: 120, removed: false }]));
      await post("room-edit", id, draft({ room: "living", name: "Зал" }));
      await post("room-edit", id, draft({ room: "bedroom-2", name: "Кабинет" }));
      await post("opening-edit", id, ops([{ key: "uNEWWIN01", kind: "window", c: [100, 0], w_cm: 120, removed: false }]));
      const g = await reparseLeased(id);
      expect(g.edits?.map((e) => e.srcId)).toEqual(["r2"]);
      expect(g.draftEdits?.map((e) => [e.srcId, e.name])).toEqual([["r1", "Зал"], ["r3", "Кабинет"]]);
      expect(g.openingEdits?.map((e) => [e.key, e.widthCm])).toEqual([["s0", 90]]);
      expect(g.draftOpeningEdits?.map((e) => e.key)).toEqual(["uNEWWIN01"]);
      // во время перечитывания — новый черновик проёма: воркер его не видел
      await post("opening-edit", id, ops([{ key: "uLATEWIN1", kind: "window", c: [900, 0], w_cm: 100, removed: false }]));
      const out = JSON.stringify(bundleOf(id, { rev: "reparsed" }));
      const map: TrialReparseMap = { released: [], k: 1.5,
        rooms: [{ panel: "p0", from: "r2", to: "r1", anchor: { x: 0.1, y: 0.2 } }],
        openings: [{ panel: "p0", key: "s0", to: "s1", srcIdx: 1, srcC: [600, 225], c: [600, 225] }],
        drafts: {
          rooms: [{ panel: "p0", from: "r1", to: "r2", anchor: { x: 0.3, y: 0.4 } }],     // обмен номерами с подтверждённой
          openings: [{ panel: "p0", key: "uNEWWIN01", to: "uNEWWIN01", srcIdx: null, srcC: null, c: [150, 0] }],
          dropped: [{ kind: "room", panel: "p0", key: "r3", why: "у комнаты правки нет однозначной пары" }] } };
      const w = await W();
      const pub = await w.publishRebuild(lease(g, id), out, sha(out), c().dir, PIN, undefined, map);
      expect(pub).toMatchObject({ repeated: false });
      const ver = (pub as { version: number }).version;
      expect(await c().pg`select room_key, name, anchor, confirmed_at is not null as confirmed, draft->'anchor' as da, draft->'w_cm' as dw
          from trial_room_edits where job_id = ${id} order by room_key`).toEqual([
        { room_key: "p0|r1", name: expect.any(String), anchor: { x: 0.1, y: 0.2 }, confirmed: true, da: { x: 0.1, y: 0.2 }, dw: 500 },
        { room_key: "p0|r2", name: "Зал", anchor: { x: 0.3, y: 0.4 }, confirmed: false, da: null, dw: null }]);
      // центр в черновике подтверждённого проёма — в масштабе перечитанного плана (× k)
      expect(await opRows(id)).toMatchObject([
        { op_key: "p0|s1", c: [600, 225], width_cm: 90, confirmed: true, draft: { c: [600, 225], width_cm: 120 } },
        { op_key: "p0|uNEWWIN01", c: [150, 0], confirmed: false }]);
      const gone = [
        { kind: "room", panel: "p0", key: "r3", name: "Кабинет", code: "gone", why: "у комнаты правки нет однозначной пары" },
        { kind: "opening", panel: "p0", key: "uLATEWIN1", name: "window", code: "late", why: "план перечитан, пока правка ждала подтверждения" }];
      const v = (await get("edits", id)).body;
      expect(v).toMatchObject({ version: ver, drafts: 4, dropped: gone });
      expect(await post("confirm", id, confirm({ base_version: ver }))).toMatchObject({ status: 202, body: { confirmed: { rooms: 2, openings: 2 } } });
      expect((await get("edits", id)).body).toMatchObject({ drafts: 0, dropped: [] });
    });

    it("перечитать старым воркером (карта без `drafts`): черновики не трогаются, причин нет", async () => {
      const id = await doneJob();
      await post("room-edit", id, draft({ room: "living", name: "Зал" }));
      const g = await reparseLeased(id);
      const out = JSON.stringify(bundleOf(id, { rev: "old-worker" }));
      await (await W()).publishRebuild(lease(g, id), out, sha(out), c().dir, PIN, undefined, { released: [], rooms: [], openings: [] });
      expect(await edits(id)).toMatchObject([{ room_key: "p0|r1", confirmed: false }]);
      expect((await get("edits", id)).body).toMatchObject({ drafts: 1, dropped: [] });
    });

    it("свой проём подтверждён, но не построен (пересборка упала), затем снят черновиком: после кнопки его нет ни в сборке, ни в edits", async () => {
      const id = await doneJob();
      await post("opening-edit", id, ops([{ key: "uWINDOW01", kind: "window", c: [100, 0], w_cm: 120, removed: false }]));
      await post("confirm", id, confirm());
      await c().pg`update trial_rebuilds set status = 'failed', error_code = 'boom' where job_id = ${id}`;
      expect(await opRows(id)).toMatchObject([{ op_key: "p0|uWINDOW01", confirmed: true, built: false, removed: false }]);
      // в версии его нет: снятие — черновик «снят» на подтверждённой строке, а не «вернули как было»
      expect(await post("opening-edit", id, ops([{ key: "uWINDOW01", kind: "window", c: [100, 0], w_cm: 120, removed: true }])))
        .toMatchObject({ status: 200, body: { draft: true } });
      expect((await get("edits", id)).body).toMatchObject({ drafts: 1, openings: [{ key: "uWINDOW01", removed: true }] });
      expect(await post("confirm", id, confirm())).toMatchObject({ status: 202, body: { confirmed: { rooms: 0, openings: 0 } } });
      expect(await opRows(id)).toEqual([]);
      expect((await get("edits", id)).body).toMatchObject({ drafts: 0, openings: [] });
      expect((await (await W()).claimRebuild("w1", { edit: true }))).toMatchObject({ kind: "edit", openingEdits: [] });
    });

    it("S4: тяга общей стены — контуры двух комнат черновиком, `GET edits` их отдаёт, проём на сдвинутой стене проверяется по ним, подтверждение → воркеру", async () => {
      await c().pg.unsafe(await fs.readFile(path.join(process.cwd(), "db/init/055-trial-room-contour.sql"), "utf8"));       // повтор файла безвреден
      const id = await doneJob();
      // стена гостиной и спальни-1 (x = 400) вытянута на 50 см; w_cm/d_cm клиента — враньё: охват и площадь считает сервер
      const living = [[0, 0], [450, 0], [450, 300], [0, 300]], bed = [[450, 0], [800, 0], [800, 300], [450, 300]];
      expect(await post("room-edit", id, draft({ room: "living", name: "Гостиная", w_cm: 999, d_cm: 999, contour: living })))
        .toMatchObject({ status: 200, body: { ok: true, draft: true, area_m2: 13.5 } });
      expect(await post("room-edit", id, draft({ w_cm: 999, d_cm: 999, contour: bed }))).toMatchObject({ status: 200, body: { draft: true, area_m2: 10.5 } });
      expect(await post("room-edit", id, draft({ contour: [[0, 0], [10, 0]] }))).toMatchObject({ status: 400 });
      expect(await post("room-edit", id, draft({ contour: [[450, 0], [800, 300], [800, 0], [450, 300]] }))).toMatchObject({ status: 422, body: { error: "bad_contour" } });
      expect(await post("room-edit", id, draft({ contour: [[450, 0], [480, 0], [480, 300], [450, 300]] }))).toMatchObject({ status: 422, body: { error: "side_min" } });
      expect(await c().pg`select room_key, w_cm, d_cm, contour from trial_room_edits where job_id = ${id} order by room_key`).toEqual([
        { room_key: "p0|r1", w_cm: 450, d_cm: 300, contour: living }, { room_key: "p0|r2", w_cm: 350, d_cm: 300, contour: bed }]);
      // страница после перезагрузки: контуры в `GET edits`
      const view = (await get("edits", id)).body as { rooms: { srcId: string; w_cm: number; contour: unknown }[] };
      expect(view.rooms.map((r) => [r.srcId, r.w_cm, r.contour])).toEqual([["r1", 450, living], ["r2", 350, bed]]);
      // проём на сдвинутой стене (x = 450): длина стены 300 — окно 300 влезает, 310 нет (по контуру опубликованной версии стены x = 450 нет вовсе)
      const win = (w: number) => ({ k: KEY, request_id: rq(), base_version: 1, panel: "p0", draft: true,
        ops: [{ key: "uMOVEDWIN1", kind: "window", c: [450, 150], w_cm: w, removed: false }] });
      expect(await post("opening-edit", id, win(310))).toMatchObject({ status: 422, body: { error: "wall_short" } });
      expect(await post("opening-edit", id, win(300))).toMatchObject({ status: 200, body: { draft: true } });
      // подтверждение: контур из черновика попадает в столбец и едет воркеру
      expect(await post("confirm", id, confirm())).toMatchObject({ status: 202, body: { confirmed: { rooms: 2, openings: 1 } } });
      expect((await c().pg`select room_key, contour from trial_room_edits where job_id = ${id} order by room_key`)[1])
        .toMatchObject({ room_key: "p0|r2", contour: bed });
      expect((await (await W()).claimRebuild("w1", { edit: true }))!).toMatchObject({ kind: "edit", confirm: true,
        edits: [{ srcId: "r1", wCm: 450, contour: living }, { srcId: "r2", wCm: 350, dCm: 300, contour: bed }] });
    });

    it("лимит черновиков: сверх — 429 draft_limit, порция откатывается; кнопка подтверждает все", async () => {
      const id = await doneJob();
      const { TRIAL_ROOM_EDIT_LIMITS } = await import("@/lib/trial/upload-limits");
      for (let i = 0; i < TRIAL_ROOM_EDIT_LIMITS.drafts; i++) {
        await c().pg`insert into trial_opening_edits (job_id, op_key, panel, kind, c, width_cm, request_id)
          values (${id}, ${`p0|uFILL${String(i).padStart(4, "0")}`}, 'p0', 'door', '[100, 0]', 80, ${`fill-${String(i).padStart(6, "0")}`})`;
      }
      expect(await post("room-edit", id, draft())).toMatchObject({ status: 429, body: { error: "draft_limit" } });
      expect(await edits(id)).toEqual([]);
      expect(await post("confirm", id, confirm())).toMatchObject({ status: 202, body: { confirmed: { rooms: 0, openings: TRIAL_ROOM_EDIT_LIMITS.drafts } } });
    });

    it("Z177: партнёрское задание (канал try, TRY_LOGIN=1) — черновик, подтверждение и повтор не трогают журнал лимитов; событие «ссылка открыта» — один раз", async () => {
      const id = await doneJob();
      const pid = "z177-g-ledger";
      await c().pg`insert into partners (id, name) values (${pid}, ${pid}) on conflict do nothing`;
      await c().pg`alter table trial_jobs add column if not exists source_channel text`;
      await c().pg`alter table trial_jobs add column if not exists created_by_staff_id bigint`;
      await c().pg`update trial_jobs set partner_id = ${pid}, source_channel = 'try' where id = ${id}`;
      await c().pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${pid}, 'reserve', -1, ${id})`;
      const ledger = () => c().pg`select kind, qty, job_id from partner_limit_ledger where partner_id = ${pid} order by id`;
      const before = await ledger();
      const events: string[] = [];
      const { setAgentEventSink } = await import("@/lib/trial/agent-events");
      setAgentEventSink((name, f) => { events.push(`${name}:${f.jobId}:${String(f.detail?.by)}`); });
      const was = { own: process.env.TRIAL_OWN_KEY, login: process.env.TRY_LOGIN };
      process.env.TRIAL_OWN_KEY = "z177-test-owner-key-" + "0123456789".repeat(3);
      process.env.TRY_LOGIN = "1";                                              // один переключатель входа; PARTNER_API не нужен (решение директора №2, п. 1)
      const { LK_COOKIE, signLkToken } = await import("@/lib/lk/session");
      const [staff] = await c().pg`insert into partner_staff (partner_id, email, role) values (${pid}, 'confirm-led@z177.test', 'admin') returning id`;
      const cookie = `${LK_COOKIE}=${signLkToken(Number(staff!.id), Date.now())!}`;     // права проверяются при каждой правке: нужен вход
      const call = async (route: "room-edit" | "confirm", b: Record<string, unknown>) => {
        const mod = route === "room-edit" ? await import("@/app/api/trial/[id]/room-edit/route") : await import("@/app/api/trial/[id]/confirm/route");
        const r = await mod.POST(new Request(`http://app/api/trial/${id}/${route}`, { method: "POST", body: JSON.stringify(b), headers: { cookie } }), { params: Promise.resolve({ id }) });
        return { status: r.status, body: (await r.json()) as Record<string, unknown> };
      };
      try {
        expect(await call("room-edit", draft())).toMatchObject({ status: 200, body: { ok: true, draft: true } });
        const b = confirm();
        expect(await call("confirm", b)).toMatchObject({ status: 202, body: { ok: true, repeated: false } });
        expect(await call("confirm", b)).toMatchObject({ status: 202, body: { ok: true, repeated: true } });
        expect(await call("room-edit", draft({ room: "living", name: "Гостиная", request_id: rq() }))).toMatchObject({ status: 200 });
        const { isConfirmed } = await import("@/lib/trial/repo-confirm");
        expect(await isConfirmed(id)).toBe(true);
        expect(await isConfirmed("NoSuchJob0000000000000")).toBe(false);
        expect(await ledger()).toEqual(before);                                   // ни копейки: правки и подтверждение денег не трогают
        expect(events).toEqual([`tour.published:${id}:confirm`]);                  // повтор того же request_id события не даёт
      } finally {
        setAgentEventSink(null);
        for (const [k, v] of [["TRIAL_OWN_KEY", was.own], ["TRY_LOGIN", was.login]] as const) { if (v === undefined) delete process.env[k]; else process.env[k] = v; }
        await c().pg`delete from partner_staff where email = 'confirm-led@z177.test'`;
        await c().pg`delete from partner_limit_ledger where partner_id = ${pid}`;
        await c().pg`update trial_jobs set partner_id = null, source_channel = null where id = ${id}`;
        await c().pg`delete from partners where id = ${pid}`;
      }
    });
  });
}
