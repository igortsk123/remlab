import { describe, expect, it } from "vitest";
import type postgresT from "postgres";

import { sampleResult } from "./_trial-helpers";

// Отметки владельца и «очередь занята» на НАСТОЯЩЕЙ Postgres (T-try-etazhi-1, ADR-0498; миграция 040): отметка только у готового задания с блоком читателя
// Этажей, поля читателя пишет сервер из результата (не из тела); каждая отметка — новая строка, главная последняя; страница проверки и отметка — только по
// ключу владельца `?o=` (без него 404, как «нет такого»); воркер забирает несинхронизированные и подтверждает (повтор безвреден); причина паузы воркера
// → `queueBusy` у задания в очереди только при читателе etazhi. Подключается внутрь `describe` файла trial-claim.test.ts.

type Ctx = {
  pg: ReturnType<typeof postgresT>;
  repo: typeof import("@/lib/trial/repo-worker");
  seed: () => Promise<{ id: string }>;
  dir: string;
  token: string;
};

const OWN = "O".repeat(40);
const ETAZHI = {
  reader: "etazhi", snapshot: { name: "20261128-0400", sha256: "c".repeat(64), date: "28.11.2026 04:00" }, verdict: "fix",
  verdictText: "У комнаты нет входа", rules: [{ code: "П3", text: "у комнаты нет входа" }], scale: { status: "area", lin: 0.03 },
  sheetSha: "0123456789abcdef", readAt: "2026-11-28T21:00:00Z",
};

export function marksDbTests(c: () => Ctx): void {
  describe("отметки владельца (/try, путь Этажей)", () => {
    const done = async (etazhi: unknown = ETAZHI, status = "done") => {
      const { id } = await c().seed();
      await c().pg`update trial_jobs set status = ${status}, result = ${c().pg.json(sampleResult(etazhi ? { etazhi } : {}) as never)} where id = ${id}`;
      return id;
    };
    const mark = async (id: string, body: Record<string, unknown>, o: string | null = OWN) => {
      const { POST } = await import("@/app/api/trial/[id]/mark/route");
      const r = await POST(new Request(`http://app/api/trial/${id}/mark${o ? `?o=${o}` : ""}`, { method: "POST", body: JSON.stringify(body) }),
        { params: Promise.resolve({ id }) });
      return { status: r.status, body: (await r.json()) as Record<string, any> }; // eslint-disable-line @typescript-eslint/no-explicit-any
    };
    const get = async (id: string, o: string | null = OWN) => {
      const { GET } = await import("@/app/api/trial/[id]/mark/route");
      const r = await GET(new Request(`http://app/api/trial/${id}/mark${o ? `?o=${o}` : ""}`), { params: Promise.resolve({ id }) });
      return { status: r.status, body: (await r.json()) as Record<string, any> }; // eslint-disable-line @typescript-eslint/no-explicit-any
    };
    const withKey = async (fn: () => Promise<void>) => {
      const was = process.env.TRIAL_OWN_KEY;
      process.env.TRIAL_OWN_KEY = OWN;
      try { await fn(); } finally { if (was === undefined) delete process.env.TRIAL_OWN_KEY; else process.env.TRIAL_OWN_KEY = was; }
    };

    it("без ключа владельца (или с чужим, или ключа на сервере нет) — 404, в таблицу ничего не попадает", async () => {
      const id = await done();
      await withKey(async () => {
        expect((await mark(id, { mark: "build" }, null)).status).toBe(404);
        expect((await mark(id, { mark: "build" }, "X".repeat(40))).status).toBe(404);
        expect((await get(id, "X".repeat(40))).status).toBe(404);
      });
      delete process.env.TRIAL_OWN_KEY;
      expect((await mark(id, { mark: "build" })).status).toBe(404);                       // ключа на сервере нет — пропуска нет ни у кого
      expect(await c().pg`select 1 from trial_owner_marks where job_id = ${id}`).toHaveLength(0);
    });

    it("отметка: поля читателя — из результата задания, не из тела; GET отдаёт последнюю и итог читателя", async () => {
      const id = await done();
      await withKey(async () => {
        const a = await mark(id, { mark: "fix", comment: "  кухня слита с коридором ", reader: "legacy", sheetSha: "f".repeat(16) });
        expect(a, JSON.stringify(a.body)).toMatchObject({ status: 201 });
        expect(a.body.mark).toMatchObject({ jobId: id, mark: "fix", comment: "кухня слита с коридором", reader: "etazhi", sheetSha: "0123456789abcdef",
          snapshot: "20261128-0400", snapshotSha: "c".repeat(64), verdict: "fix", rules: [{ code: "П3", text: "у комнаты нет входа" }] });
        const b = await mark(id, { mark: "build" });                                      // передумал: новая строка, главная — последняя
        expect(b.status).toBe(201);
        const g = await get(id);
        expect(g.body.mark).toMatchObject({ id: b.body.mark.id, mark: "build", comment: "" });
        expect(g.body.summary).toMatchObject({ rooms: 1, etazhi: { reader: "etazhi", verdict: "fix" }, scale: { status: "not_verified" } });
        expect(await c().pg`select 1 from trial_owner_marks where job_id = ${id}`).toHaveLength(2);
        expect((await mark(id, { mark: "maybe" })).status).toBe(400);                     // кнопок две
        expect((await mark(id, { mark: "fix", comment: "x".repeat(2001) })).status).toBe(400);
      });
    });

    it("не готово → 409 not_done; прежний путь (без блока читателя) → 409 not_etazhi; нет такого → 404", async () => {
      const running = await done(ETAZHI, "running");
      const legacy = await done(null);
      await withKey(async () => {
        expect(await mark(running, { mark: "build" })).toMatchObject({ status: 409, body: { error: "not_done" } });
        expect(await mark(legacy, { mark: "build" })).toMatchObject({ status: 409, body: { error: "not_etazhi" } });
        expect((await get(legacy)).body.summary).toMatchObject({ etazhi: null });
        expect((await mark("Z".repeat(22), { mark: "build" })).status).toBe(404);
      });
    });

    it("воркер: несинхронизированные по порядку → подтверждение → больше не приходят; повтор безвреден; без токена — отказ", async () => {
      const id = await done();
      await withKey(async () => { await mark(id, { mark: "fix", comment: "раз" }); await mark(id, { mark: "build", comment: "два" }); });
      const { GET, POST } = await import("@/app/api/trial/worker/marks/route");
      const auth = { authorization: `Bearer ${c().token}` };
      expect((await GET(new Request("http://app/api/trial/worker/marks"))).status).toBeGreaterThanOrEqual(401);
      const first = (await (await GET(new Request("http://app/api/trial/worker/marks", { headers: auth }))).json()) as { marks: { id: number; comment: string }[] };
      expect(first.marks.map((m) => m.comment)).toEqual(["раз", "два"]);
      const ids = first.marks.map((m) => m.id);
      const ack = () => POST(new Request("http://app/api/trial/worker/marks", { method: "POST", headers: auth, body: JSON.stringify({ ids }) }));
      expect(await (await ack()).json()).toMatchObject({ ok: true, synced: 2 });
      expect(await (await ack()).json()).toMatchObject({ ok: true, synced: 0 });
      const again = (await (await GET(new Request("http://app/api/trial/worker/marks", { headers: auth }))).json()) as { marks: unknown[] };
      expect(again.marks).toEqual([]);
    });

    it("«очередь занята»: воркер с причиной паузы → queueBusy у ждущего задания только при читателе etazhi; живой опрос причину снимает", async () => {
      const { id } = await c().seed();
      const pub = await import("@/lib/trial/repo-public");
      const was = process.env.TRIAL_READER;
      try {
        process.env.TRIAL_READER = "etazhi";
        await c().repo.touchWorker("w-busy", "t", "etazhi_queue_busy: потолок прогонов за сутки: 10 из 10");
        expect(await pub.jobView(id)).toMatchObject({ reader: "etazhi", status: "queued", queueBusy: true });
        await c().repo.touchWorker("w-busy", "t");
        expect(await pub.jobView(id)).toMatchObject({ queueBusy: false });
        expect(await pub.jobView(id)).toMatchObject({ queueBusy: false, queueFreeAt: null });
        await c().repo.touchWorker("w-busy", "t", "etazhi_queue_busy: потолок прогонов за сутки: 10 из 10 — освободится в 08:12 UTC; свободно с 2026-12-18T08:12:00Z");
        expect(await pub.jobView(id)).toMatchObject({ queueBusy: true, queueFreeAt: "2026-12-18T08:12:00Z" });
        await c().repo.touchWorker("w-busy", "t", "etazhi_queue_busy: страж недели");
        expect(await pub.jobView(id)).toMatchObject({ queueBusy: true, queueFreeAt: null });
        process.env.TRIAL_READER = "legacy";
        expect(await pub.jobView(id)).toMatchObject({ reader: "legacy", queueBusy: false });
      } finally { if (was === undefined) delete process.env.TRIAL_READER; else process.env.TRIAL_READER = was; }
    });
  });
}
