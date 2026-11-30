import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import type postgresT from "postgres";

import { bundleOf } from "./_trial-bundle-db";
import { sampleResult } from "./_trial-helpers";

// Правка окон и дверей ВЛАДЕЛЬЦЕМ на странице итога Э4 (план try-skvoznoy-02, срез С4; T-try-S4) на НАСТОЯЩЕЙ Postgres: ручка
// `owner-opening-edit` — только по ключу владельца `?o=` (без него 404), «Сохранить» сразу пересборка (черновика нет, даже если страница его
// попросит), отказы `stale` / `busy` / `edit_limit`; ручка агента `opening-edit` (ключ `k`) на пути Этажей открыта (S1 плана try-redaktor-plana-01) — чужой ключ 403; вид для страницы —
// стены и площади из плана для 3D, проёмы с ключами из версии данных, размер листа, ход пересборки; план от воркера — исходный и текущий
// (`edited` меняет только текущий; задание до С4 — исходным становится прежний текущий), воркер берёт исходный по Bearer.
// Подключается внутрь `describe` trial-claim.test.ts (тот чистит таблицы и папку перед каждым тестом).

type Ctx = {
  pg: ReturnType<typeof postgresT>;
  repo: typeof import("@/lib/trial/repo-worker");
  seed: () => Promise<{ id: string }>;
  dir: string;
  token: string;
};

const OWN = "S".repeat(40);
const KEY = "F".repeat(22);
const sha = (s: string) => createHash("sha256").update(s).digest("hex");
const PIN = async (): Promise<"exists"> => "exists";
/** План для 3D: квартира 6×4 м, две комнаты (у кухни площадь с листа), стены наружные и перегородка; проёмы — дверь в перегородке и окно. */
const PLAN = {
  version: 1, units: "m", levels: [{ id: "L1", name: "Квартира",
    walls: [{ id: "w_top", from: [0, 0], to: [6, 0], kind: "exterior" }, { id: "w_r", from: [6, 0], to: [6, 4], kind: "exterior" },
      { id: "w_bot", from: [6, 4], to: [0, 4], kind: "exterior" }, { id: "w_l", from: [0, 4], to: [0, 0], kind: "exterior" },
      { id: "w_mid", from: [3, 0], to: [3, 4], kind: "interior", thickness: 0.1 }],
    rooms: [{ id: "r_k", name: "Кухня", polygon: [[0, 0], [3, 0], [3, 4], [0, 4]], area: 10.5 },
      { id: "r_1", name: "Комната", polygon: [[3, 0], [6, 0], [6, 4], [3, 4]], area: 10.7 }],
    openings: [{ id: "d1", wall: "w_mid", type: "door", offset: 1.6, width: 0.8 }, { id: "win", wall: "w_top", type: "window", offset: 4, width: 1.2 }] }],
};
const room = (id: string, src: string, x: number) => ({ id, src_id: src, name: id, kind: "bedroom", areaM2: 12, bbox: { x, y: 0, w: 300, d: 400 },
  contour: [[x, 0], [x + 300, 0], [x + 300, 400], [x, 400]], flags: [] });
const bundle = (id: string) => JSON.stringify(bundleOf(id, {
  rev: 1, apartment_rooms: [{ id: "living", titleRu: "Кухня", furniture_state: "ready" }],
  trial: { job_id: id, panels: [{ id: "p0", title: "Квартира", sheet: { x0: 100, y0: 50, pxPerCm: 0.5 }, rooms: [room("kitchen", "p0-r0", 0), room("room-1", "p0-r1", 300)],
    walls: [], openings: [{ kind: "door", c: [300, 200], widthCm: 80, exterior: false }, { kind: "window", c: [460, 0], widthCm: 120, exterior: true }] }] },
}));

export function ownerS4DbTests(c: () => Ctx): void {
  describe("С4: окна и двери владельца на странице итога Э4", () => {
    const withEnv = async (fn: () => Promise<void>) => {
      const was = { o: process.env.TRIAL_OWN_KEY, r: process.env.TRIAL_READER };
      process.env.TRIAL_OWN_KEY = OWN; process.env.TRIAL_READER = "etazhi";
      try { await fn(); } finally {
        if (was.o === undefined) delete process.env.TRIAL_OWN_KEY; else process.env.TRIAL_OWN_KEY = was.o;
        if (was.r === undefined) delete process.env.TRIAL_READER; else process.env.TRIAL_READER = was.r;
      }
    };
    const putPlan = async (id: string, body: unknown, auth = true) => {
      const { POST } = await import("@/app/api/trial/worker/[id]/plan/route");
      return POST(new Request(`http://app/api/trial/worker/${id}/plan`, { method: "POST", body: JSON.stringify(body),
        headers: { "content-type": "application/json", ...(auth ? { authorization: `Bearer ${c().token}` } : {}) } }), { params: Promise.resolve({ id }) });
    };
    const origPlan = async (id: string, auth = true) => {
      const { GET } = await import("@/app/api/trial/worker/[id]/plan/route");
      return GET(new Request(`http://app/api/trial/worker/${id}/plan`, { headers: auth ? { authorization: `Bearer ${c().token}` } : {} }),
        { params: Promise.resolve({ id }) });
    };
    const doneJob = async () => {
      const { id } = await c().seed();
      const a = (await c().repo.claim(`w-${id}`))!;
      const f = { id, attempt: a.attempt, leaseToken: a.leaseToken };
      const { publishBundle } = await import("@/lib/trial/repo-bundle");
      await publishBundle(f, bundle(id), sha(bundle(id)), c().dir, PIN);
      await c().repo.acceptResult(f, JSON.stringify(sampleResult()), "r".repeat(64));
      const { editKeyHash } = await import("@/lib/trial/edit-key");
      await c().pg`update trial_jobs set edit_key_hash = ${editKeyHash(KEY)} where id = ${id}`;
      expect((await putPlan(id, { id, plan: PLAN })).status).toBe(200);
      return id;
    };
    const route = () => import("@/app/api/trial/[id]/owner-opening-edit/route");
    const get = async (id: string, o: string | null = OWN) => {
      const r = await (await route()).GET(new Request(`http://app/api/trial/${id}/owner-opening-edit${o ? `?o=${o}` : ""}`), { params: Promise.resolve({ id }) });
      return { status: r.status, body: (await r.json()) as Record<string, any> }; // eslint-disable-line @typescript-eslint/no-explicit-any
    };
    const post = async (id: string, b: Record<string, unknown>, o: string | null = OWN) => {
      const r = await (await route()).POST(new Request(`http://app/api/trial/${id}/owner-opening-edit${o ? `?o=${o}` : ""}`,
        { method: "POST", body: JSON.stringify(b) }), { params: Promise.resolve({ id }) });
      return { status: r.status, body: (await r.json()) as Record<string, unknown> };
    };
    const op = (over: Record<string, unknown> = {}) => ({ key: "s0", kind: "door", c: [300, 250], w_cm: 90, removed: false, ...over });
    const body = (over: Record<string, unknown> = {}) => ({ request_id: "owner-000001", base_version: 1, panel: "p0", ops: [op()], ...over });
    const rebuilds = (id: string) => c().pg`select kind, status from trial_rebuilds where job_id = ${id} order by created_at`;

    it("вид для страницы: стены и площади из плана для 3D, проёмы с ключами, размер листа; без ключа владельца — 404", async () => {
      const id = await doneJob();
      await withEnv(async () => {
        expect((await get(id, null)).status).toBe(404);
        expect((await get(id, "X".repeat(40))).status).toBe(404);
        const { status, body: v } = await get(id);
        expect(status).toBe(200);
        expect(v).toMatchObject({ version: 1, sheetSize: { w: 1200, h: 900 }, rebuild: null });
        const p = v.panels[0];
        expect(p).toMatchObject({ id: "p0", title: "Квартира", sheet: { x0: 100, y0: 50, pxPerCm: 0.5 } });
        expect(p.rooms.map((r: { srcId: string; areaM2: number }) => [r.srcId, r.areaM2])).toEqual([["p0-r0", 10.5], ["p0-r1", 10.7]]);
        expect(p.walls).toHaveLength(5);
        expect(p.walls[0]).toEqual({ a: [0, 0], b: [600, 0], t: 30, exterior: true });
        expect(p.walls[4]).toEqual({ a: [300, 0], b: [300, 400], t: 10, exterior: false });     // своя толщина плана
        expect(p.openings.map((o: { key: string; kind: string }) => [o.key, o.kind])).toEqual([["s0", "door"], ["s1", "window"]]);
      });
    });

    it("«Сохранить» — сразу пересборка (черновик страница не заказывает), ход виден; ручка агента `k` на Этажах открыта (S1): чужой ключ — 403, пересборки нет", async () => {
      const id = await doneJob();
      await withEnv(async () => {
        const { POST } = await import("@/app/api/trial/[id]/opening-edit/route");
        const agent = await POST(new Request(`http://app/api/trial/${id}/opening-edit`, { method: "POST",
          body: JSON.stringify({ ...body(), k: "G".repeat(22) }) }), { params: Promise.resolve({ id }) });
        expect(agent.status).toBe(403);
        expect((await post(id, body(), null)).status).toBe(404);
        const r = await post(id, body({ draft: true, ops: [op(), op({ key: "uNEWWIN01", kind: "window", c: [150, 0], w_cm: 100 })] }));
        expect(r).toMatchObject({ status: 202, body: { ok: true, unchanged: false, edit: { status: "queued" } } });
        expect(await rebuilds(id)).toEqual([{ kind: "edit", status: "queued" }]);
        const rows = await c().pg`select op_key, kind, width_cm, removed, confirmed_at is not null as ok, draft from trial_opening_edits where job_id = ${id} order by op_key`;
        expect(rows).toEqual([{ op_key: "p0|s0", kind: "door", width_cm: 90, removed: false, ok: true, draft: null },
          { op_key: "p0|uNEWWIN01", kind: "window", width_cm: 100, removed: false, ok: true, draft: null }]);
        expect((await get(id)).body.rebuild).toMatchObject({ state: "queued", error: null });
        expect((await post(id, body())).body).toMatchObject({ repeated: true });                // повтор нажатия — та же пересборка
        expect(await rebuilds(id)).toHaveLength(1);
        await c().pg`update trial_rebuilds set status = 'failed', error_code = 'pipeline_error' where job_id = ${id}`;
        expect((await get(id)).body.rebuild).toMatchObject({ state: "failed", error: "pipeline_error" });
      });
    });

    it("отказы: ничего не изменилось — 200; устарела — 409 stale с версией; идёт другая пересборка — 409 busy; лимит суток — 429", async () => {
      const id = await doneJob();
      await withEnv(async () => {
        expect(await post(id, body({ ops: [op({ c: [300, 200], w_cm: 80 })] }))).toMatchObject({ status: 200, body: { unchanged: true, edit: null } });
        expect(await post(id, body({ base_version: 2 }))).toMatchObject({ status: 409, body: { error: "stale", version: 1 } });
        expect(await post(id, body({ ops: [op({ key: "s9" })] }))).toMatchObject({ status: 422, body: { error: "bad_opening" } });
        await c().pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version) values ('rb-busy', ${id}, 'req-busy0001', '["*"]', 1)`;
        await c().pg`update trial_rebuilds set status = 'running' where id = 'rb-busy'`;
        expect(await post(id, body())).toMatchObject({ status: 409, body: { error: "busy" } });
        await c().pg`update trial_rebuilds set status = 'done' where id = 'rb-busy'`;
        for (let i = 0; i < 30; i++) {
          await c().pg`insert into trial_rebuilds (id, job_id, kind, status, request_id, rooms, base_version)
            values (${`rb-day-${i}`}, ${id}, 'edit', 'done', ${`req-day-${String(i).padStart(4, "0")}`}, '["*"]', 1)`;
        }
        expect(await post(id, body({ request_id: "owner-000002" }))).toMatchObject({ status: 429, body: { error: "edit_limit" } });
      });
    });

    it("план от воркера: исходный и текущий; с правками — только текущий; воркер берёт исходный; задание до С4 — исходным становится прежний", async () => {
      const id = await doneJob();
      const file = (orig: boolean) => fs.readFile(path.join(c().dir, `${id}.plan${orig ? "-orig" : ""}.json`), "utf8").then((t) => JSON.parse(t) as unknown);
      expect(await file(true)).toEqual(PLAN);
      const edited = { ...PLAN, levels: [{ ...PLAN.levels[0]!, openings: [PLAN.levels[0]!.openings[1]!] }] };
      expect((await putPlan(id, { id, plan: edited, edited: true })).status).toBe(200);
      expect(await file(false)).toEqual(edited);
      expect(await file(true)).toEqual(PLAN);
      expect((await origPlan(id, false)).status).toBe(401);
      expect(await (await origPlan(id)).json()).toEqual({ ok: true, plan: PLAN });
      expect((await origPlan("N".repeat(22))).status).toBe(404);
      expect((await putPlan(id, { id, plan: PLAN, edited: false })).status).toBe(400);     // метка — только true
      // задание, чей план лёг до С4: исходного файла нет
      const old = await doneJob();
      await fs.rename(path.join(c().dir, `${old}.plan-orig.json`), path.join(c().dir, `${old}.plan-bak.json`));
      expect((await putPlan(old, { id: old, plan: edited, edited: true })).status).toBe(200);
      expect(JSON.parse(await fs.readFile(path.join(c().dir, `${old}.plan-orig.json`), "utf8"))).toEqual(PLAN);
      expect(await (await origPlan(old)).json()).toEqual({ ok: true, plan: PLAN });
    });
  });
}
