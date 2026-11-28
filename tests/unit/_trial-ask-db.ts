import { promises as fs } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import type postgresT from "postgres";

import { sampleResult } from "./_trial-helpers";

// «Спросить площади» на НАСТОЯЩЕЙ Postgres (план try-ploshchadi-01): вопрос воркера под арендой задания (файлы в папке задания, базы нет);
// ответ человека — «пропустить» или числа; числа идут пересборкой вида `listing` с источником `person` (без нового платного чтения); принимаются
// и пока план ЧИТАЕТСЯ (до v1), но текст агента — нет; сомнение («сумма больше общей») — 409 с подтверждением; claim отдаёт `listingSource`.
// Подключается внутрь `describe` файла trial-claim.test.ts (тот чистит таблицы перед каждым тестом).

type Ctx = {
  pg: ReturnType<typeof postgresT>;
  repo: typeof import("@/lib/trial/repo-worker");
  seed: () => Promise<{ id: string }>;
  dir: string;
  token: string;
};

const KEY = "A".repeat(22);
const DOC = {
  v: 1, screen: "rooms", found: 0, figures: 0, named: 3, cyr: true,
  rooms: [{ n: 1, name: "Кухня", x: 294, y: 313, areaM2: null }, { n: 2, name: "Комната 1", x: 474, y: 477, areaM2: null }, { n: 3, name: "Ванная", x: 665, y: 485, areaM2: null }],
};
const JPEG = Buffer.concat([Buffer.from([0xff, 0xd8, 0xff, 0xe0]), Buffer.alloc(300, 7)]).toString("base64");

export function askDbTests(c: () => Ctx): void {
  describe("«Спросить площади»", () => {
    /** Задание взято воркером (идёт, v1 ещё нет), ключ правки — KEY. */
    const running = async () => {
      const { id } = await c().seed();
      const a = (await c().repo.claim(`w-${id}`))!;
      const { editKeyHash } = await import("@/lib/trial/edit-key");
      await c().pg`update trial_jobs set edit_key_hash = ${editKeyHash(KEY)} where id = ${id}`;
      return { id, f: { id, attempt: a.attempt, leaseToken: a.leaseToken } };
    };
    const workerAsk = async (f: { id: string; attempt: number; leaseToken: string }, extra: Record<string, unknown> = {}) => {
      const { POST } = await import("@/app/api/trial/worker/ask/route");
      const r = await POST(new Request("http://app/x", {
        method: "POST", headers: { authorization: `Bearer ${c().token}` }, body: JSON.stringify({ ...f, ask: DOC, sheet: JPEG, ...extra }),
      }));
      return { status: r.status, body: (await r.json()) as Record<string, unknown> };
    };
    const answer = async (id: string, body: Record<string, unknown>) => {
      const { POST } = await import("@/app/api/trial/[id]/areas/route");
      const r = await POST(new Request(`http://app/api/trial/${id}/areas`, { method: "POST", body: JSON.stringify({ k: KEY, request_id: "ar-00000001", ...body }) }),
        { params: Promise.resolve({ id }) });
      return { status: r.status, body: (await r.json()) as Record<string, unknown> };
    };
    const view = async (id: string) => (await (await import("@/lib/trial/repo-public")).jobView(id)) as Record<string, unknown>;
    const rebuilds = (id: string) => c().pg`select kind, status, request_id, listing_text, progress from trial_rebuilds where job_id = ${id}`;

    it("вопрос воркера: под арендой — принят, лист отдаётся; повтор — «уже есть»; чужая аренда — 409; без токена — отказ", async () => {
      const { id, f } = await running();
      expect(await workerAsk(f)).toMatchObject({ status: 200, body: { ok: true, stored: true } });
      expect(await workerAsk(f)).toMatchObject({ status: 200, body: { ok: true, stored: false } });
      expect(await workerAsk({ ...f, leaseToken: "z".repeat(24) })).toMatchObject({ status: 409, body: { error: "lease_lost" } });
      const v = await view(id);
      expect(v.ask).toMatchObject({ screen: "rooms", sheet: true, answered: null });
      expect(((v.ask as { rooms: unknown[] }).rooms)).toHaveLength(3);
      const { GET } = await import("@/app/api/trial/[id]/ask-sheet/route");
      const img = await GET(new Request(`http://app/api/trial/${id}/ask-sheet`), { params: Promise.resolve({ id }) });
      expect(img.status).toBe(200);
      expect(img.headers.get("content-type")).toBe("image/jpeg");
      const { POST } = await import("@/app/api/trial/worker/ask/route");
      expect((await POST(new Request("http://app/x", { method: "POST", body: JSON.stringify({ ...f, ask: DOC }) }))).status).toBe(401);
    });

    it("не картинка вместо листа — вопрос принят без листа; битый вопрос — 400", async () => {
      const { id, f } = await running();
      expect(await workerAsk(f, { sheet: Buffer.from("not a jpeg at all, just text".repeat(10)).toString("base64") })).toMatchObject({ status: 200 });
      expect((await view(id)).ask).toMatchObject({ sheet: false });
      expect((await workerAsk(f, { ask: { ...DOC, screen: "none" } })).status).toBe(400);
    });

    it("«Пропустить»: состояние видно в статусе, пересборки нет; повтор ничего не меняет", async () => {
      const { id, f } = await running();
      await workerAsk(f);
      expect(await answer(id, { skip: true })).toMatchObject({ status: 202, body: { ok: true, state: "skipped", repeated: false } });
      expect(await answer(id, { skip: true, request_id: "ar-00000002" })).toMatchObject({ status: 202, body: { state: "skipped", repeated: true } });
      expect((await view(id)).ask).toMatchObject({ answered: "skipped" });
      expect(await rebuilds(id)).toEqual([]);
    });

    it("числа, пока план ЧИТАЕТСЯ (v1 нет): принимаются как пересборка «со слов человека»; текст агента в это время — not_ready", async () => {
      const { id, f } = await running();
      await workerAsk(f);
      const { POST } = await import("@/app/api/trial/[id]/listing/route");
      const agentText = await POST(new Request(`http://app/api/trial/${id}/listing`, { method: "POST", body: JSON.stringify({ k: KEY, request_id: "txt-00000001", text: "кухня 9" }) }),
        { params: Promise.resolve({ id }) });
      expect(agentText.status).toBe(409);
      expect(await answer(id, { total: 52, rooms: [{ n: 1, m2: 9.5 }] })).toMatchObject({ status: 202, body: { ok: true, state: "sent" } });
      const rows = await rebuilds(id);
      expect(rows).toHaveLength(1);
      expect(rows[0]).toMatchObject({ kind: "listing", status: "queued", progress: { source: "person" } });
      expect(JSON.parse(rows[0]!.listing_text as string)).toEqual({ v: 1, total: 52, rooms: [{ x: 294, y: 313, m2: 9.5 }], doubtful: false });
      expect((await view(id)).ask).toMatchObject({ answered: "sent" });
      expect(await view(id)).toMatchObject({ listing: "accepted" });
    });

    it("ключ: чужой — 403, нет — 400; числа вне пределов — 422; пусто — 400", async () => {
      const { id, f } = await running();
      await workerAsk(f);
      expect((await answer(id, { k: "Z".repeat(22), total: 50 })).status).toBe(403);
      expect((await answer(id, { k: undefined, total: 50 })).status).toBe(400);
      expect(await answer(id, { total: 9 })).toMatchObject({ status: 422, body: { error: "out_of_range" } });
      expect(await answer(id, { rooms: [{ n: 9, m2: 12 }] })).toMatchObject({ status: 422, body: { error: "bad_room" } });
      expect(await answer(id, {})).toMatchObject({ status: 400, body: { error: "empty" } });
      expect(await rebuilds(id)).toEqual([]);
    });

    it("сумма комнат больше общей: 409 «проверьте цифры» с номерами; с force — принято и помечено сомнительным", async () => {
      const { id, f } = await running();
      await workerAsk(f);
      const body = { total: 20, rooms: [{ n: 1, m2: 12 }, { n: 2, m2: 15 }] };
      expect(await answer(id, body)).toMatchObject({ status: 409, body: { error: "check_figures", doubt: { why: "sum_gt_total", rooms: [1, 2] } } });
      expect(await rebuilds(id)).toEqual([]);
      expect(await answer(id, { ...body, force: true })).toMatchObject({ status: 202 });
      expect(JSON.parse((await rebuilds(id))[0]!.listing_text as string)).toMatchObject({ doubtful: true, total: 20 });
    });

    it("новое число заменяет ждущее (не склеивает); при идущей пересборке текста агента — busy", async () => {
      const { id, f } = await running();
      await workerAsk(f);
      await answer(id, { total: 50 });
      expect(await answer(id, { total: 61, request_id: "ar-00000002" })).toMatchObject({ status: 202 });
      const rows = await rebuilds(id);
      expect(rows).toHaveLength(1);
      expect(JSON.parse(rows[0]!.listing_text as string).total).toBe(61);
      await c().pg`update trial_rebuilds set progress = null where job_id = ${id}`; // теперь это ждущий текст агента
      expect(await answer(id, { total: 70, request_id: "ar-00000003" })).toMatchObject({ status: 409, body: { error: "busy" } });
    });

    it("после done воркер получает числа человека с источником `person`; старый воркер без `listing` их не видит", async () => {
      const { id, f } = await running();
      await workerAsk(f);
      await answer(id, { total: 48 });
      await c().repo.acceptResult(f, JSON.stringify(sampleResult()), "r".repeat(64));
      const claimVia = async (b: Record<string, unknown>) => {
        const { POST } = await import("@/app/api/trial/worker/claim/route");
        const r = await POST(new Request("http://app/x", { method: "POST", headers: { authorization: `Bearer ${c().token}` }, body: JSON.stringify(b) }));
        return (await r.json()) as Record<string, unknown>;
      };
      expect((await claimVia({ workerId: "old", rebuilds: true })).rebuild ?? null).toBeNull();
      const got = (await claimVia({ workerId: "new", rebuilds: true, listing: true })).rebuild as Record<string, unknown>;
      expect(got).toMatchObject({ jobId: id, kind: "listing", listingSource: "person" });
      expect(JSON.parse(got.listingText as string)).toMatchObject({ total: 48 });
    });

    it("текст агента — без `listingSource` (прежнее поведение не тронуто)", async () => {
      const { id, f } = await running();
      await c().repo.acceptResult(f, JSON.stringify(sampleResult()), "r".repeat(64));
      await c().pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, kind, listing_text) values ('t1', ${id}, 'txt-00000001', '[]', 1, 'listing', 'кухня 9')`;
      const { claimRebuild } = await import("@/lib/trial/repo-rebuild-worker");
      const got = await claimRebuild("w", { listing: true } as never, c().dir);
      expect(got).toMatchObject({ kind: "listing", listingText: "кухня 9" });
      expect(got && "listingSource" in got).toBe(false);
    });

    it("файлы вопроса лежат в папке задания и нигде больше", async () => {
      const { id, f } = await running();
      await workerAsk(f);
      await answer(id, { skip: true });
      expect((await fs.readdir(path.join(c().dir, id))).sort()).toEqual(["ask-sheet.jpg", "ask.json", "areas.json"].sort());
    });
  });
}
