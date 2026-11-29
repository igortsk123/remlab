import { promises as fs } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import type postgresT from "postgres";

import { sampleResult } from "./_trial-helpers";

// Страница итога владельца Э4 (план try-skvoznoy-02, срез С1) на НАСТОЯЩЕЙ Postgres: миграция 041 повторяется и пускает `learn`; «Комментарий для
// обучения» доходит до воркера вместе с прежними видами отметок (выдача не падает) и несёт номер записи прогона; лист и план Этажей — ТОЛЬКО по ключу
// владельца `?o=` (без него 404); план кладёт воркер по Bearer (≤2 млн знаков, нет задания — 404, снят — 410); нет плана — `hasPlan: false` (кнопки нет);
// план уходит вместе с результатом и как сирота. Подключается внутрь `describe` trial-claim.test.ts (тот чистит таблицы и папку перед каждым тестом).

type Ctx = {
  pg: ReturnType<typeof postgresT>;
  repo: typeof import("@/lib/trial/repo-worker");
  seed: () => Promise<{ id: string }>;
  dir: string;
  token: string;
};

const OWN = "O".repeat(40);
const ETAZHI = {
  reader: "etazhi", snapshot: { name: "20261128-0400", sha256: "c".repeat(64), date: "28.11.2026 04:00" }, verdict: "ready",
  verdictText: "", rules: [], scale: { status: "area", lin: 0.01 }, sheetSha: "0123456789abcdef", readAt: "2026-11-28T21:00:00Z",
};
const PLAN = { version: 1, levels: [{ id: "L1", name: "Квартира", walls: [{ id: "w1", a: [0, 0], b: [400, 0], thickness: 20 }], rooms: [] }] };

export function ownerE4DbTests(c: () => Ctx): void {
  describe("страница итога Э4 (С1): learn, лист и план по ключу владельца", () => {
    const done = async (extra: Record<string, unknown> = {}) => {
      const { id } = await c().seed();
      await c().pg`update trial_jobs set status = 'done', result = ${c().pg.json({ ...sampleResult({ etazhi: ETAZHI }), ...extra } as never)} where id = ${id}`;
      return id;
    };
    const withKey = async (fn: () => Promise<void>) => {
      const was = process.env.TRIAL_OWN_KEY;
      process.env.TRIAL_OWN_KEY = OWN;
      try { await fn(); } finally { if (was === undefined) delete process.env.TRIAL_OWN_KEY; else process.env.TRIAL_OWN_KEY = was; }
    };
    const q = (o: string | null) => (o ? `?o=${o}` : "");
    const mark = async (id: string, body: Record<string, unknown>) => {
      const { POST } = await import("@/app/api/trial/[id]/mark/route");
      const r = await POST(new Request(`http://app/api/trial/${id}/mark?o=${OWN}`, { method: "POST", body: JSON.stringify(body) }), { params: Promise.resolve({ id }) });
      return { status: r.status, body: (await r.json()) as Record<string, any> }; // eslint-disable-line @typescript-eslint/no-explicit-any
    };
    const summary = async (id: string) => {
      const { GET } = await import("@/app/api/trial/[id]/mark/route");
      const r = await GET(new Request(`http://app/api/trial/${id}/mark?o=${OWN}`), { params: Promise.resolve({ id }) });
      return ((await r.json()) as { summary: Record<string, unknown> }).summary;
    };
    const putPlan = async (id: string, body: unknown, auth = true) => {
      const { POST } = await import("@/app/api/trial/worker/[id]/plan/route");
      return POST(new Request(`http://app/api/trial/worker/${id}/plan`, { method: "POST", body: typeof body === "string" ? body : JSON.stringify(body),
        headers: { "content-type": "application/json", ...(auth ? { authorization: `Bearer ${c().token}` } : {}) } }), { params: Promise.resolve({ id }) });
    };
    const getPlan = async (id: string, o: string | null, lang = "") => {
      const { GET } = await import("@/app/api/trial/[id]/plan/route");
      return GET(new Request(`http://app/api/trial/${id}/plan${q(o)}${lang ? `&lang=${lang}` : ""}`), { params: Promise.resolve({ id }) });
    };
    const sheet = async (id: string, o: string | null) => {
      const { GET } = await import("@/app/api/trial/[id]/sheet/route");
      return GET(new Request(`http://app/api/trial/${id}/sheet${q(o)}`), { params: Promise.resolve({ id }) });
    };

    it("миграция 041 повторяется; база пускает learn и не пускает чужое", async () => {
      const sqlText = await fs.readFile(path.join(process.cwd(), "db/init/041-trial-owner-marks-learn.sql"), "utf8");
      await c().pg.unsafe(sqlText);
      await c().pg.unsafe(sqlText);
      const id = await done();
      const ins = (m: string) => c().pg`insert into trial_owner_marks (job_id, sheet_sha, reader, mark, comment) values (${id}, 'x', 'etazhi', ${m}, 'c')`;
      await ins("learn");
      await expect(ins("maybe")).rejects.toThrow();
    });

    it("learn: только с комментарием; номер записи — trace_seq задания (числом); воркер получает learn вместе с прежними видами", async () => {
      const id = await done({ traceRunId: "9999" });                                    // в результате номера не ищем: источник один — trace_seq
      await c().pg`update trial_jobs set trace_seq = 2381 where id = ${id}`;
      await withKey(async () => {
        expect((await mark(id, { mark: "learn", comment: "   " })).status).toBe(400);
        const a = await mark(id, { mark: "learn", comment: " на кухне два окна " });
        expect(a, JSON.stringify(a.body)).toMatchObject({ status: 201, body: { mark: { mark: "learn", comment: "на кухне два окна", traceRunId: 2381 } } });
        expect((await summary(id)).traceRunId).toBe(2381);
        expect((await mark(id, { mark: "fix", comment: "раз" })).status).toBe(201);
        expect((await mark(id, { mark: "build" })).status).toBe(201);
      });
      const { GET } = await import("@/app/api/trial/worker/marks/route");
      const r = await GET(new Request("http://app/api/trial/worker/marks", { headers: { authorization: `Bearer ${c().token}` } }));
      expect(r.status).toBe(200);
      const b = (await r.json()) as { marks: { mark: string; traceRunId: number | null }[] };
      expect(b.marks.map((m) => m.mark)).toEqual(["learn", "fix", "build"]);
      expect(b.marks.every((m) => m.traceRunId === 2381)).toBe(true);
      const plain = await done();                                                         // без номера записи — строка без номера, не отказ
      await withKey(async () => {
        expect((await mark(plain, { mark: "learn", comment: "x" })).body.mark.traceRunId).toBeNull();
        expect((await summary(plain)).traceRunId).toBeNull();
      });
    });

    it("лист человека: только по ключу владельца (без ключа и с чужим — 404); файл снят — превью; нет ничего — 404", async () => {
      const id = await done();
      await withKey(async () => {
        expect((await sheet(id, null)).status).toBe(404);
        expect((await sheet(id, "X".repeat(40))).status).toBe(404);
        const own = await sheet(id, OWN);
        expect(own.status).toBe(200);
        expect(own.headers.get("content-type")).toBe("image/png");
        await c().pg`update trial_jobs set input_deleted_at = now() where id = ${id}`;      // файл снят по сроку
        expect((await sheet(id, OWN)).status).toBe(404);
        await fs.writeFile(path.join(c().dir, `${id}.src.webp`), Buffer.from("RIFF\x10\x00\x00\x00WEBPVP8 ", "latin1"));
        await c().pg`update trial_jobs set preview_path = ${`${id}.src.webp`} where id = ${id}`;
        const pv = await sheet(id, OWN);
        expect([pv.status, pv.headers.get("content-type")]).toEqual([200, "image/webp"]);
      });
      delete process.env.TRIAL_OWN_KEY;
      expect((await sheet(id, OWN)).status).toBe(404);                                   // ключа на сервере нет — пропуска нет ни у кого
    });

    it("план: воркер по Bearer кладёт, владелец по ключу берёт; без ключа 404; нет плана — hasPlan false; снят — 410", async () => {
      const id = await done();
      await withKey(async () => {
        expect((await summary(id)).hasPlan).toBe(false);
        expect((await getPlan(id, OWN)).status).toBe(404);
      });
      expect((await putPlan(id, { id, plan: PLAN }, false)).status).toBe(401);
      expect((await putPlan(id, { id, plan: { version: 2, levels: [] } })).status).toBe(400);
      expect((await putPlan(id, "{")).status).toBe(400);
      expect((await putPlan("N".repeat(22), { id: "N".repeat(22), plan: PLAN })).status).toBe(404);
      expect((await putPlan(id, { id: "N".repeat(22), plan: PLAN })).status).toBe(404);
      expect((await putPlan(id, { id, plan: PLAN })).status).toBe(200);
      expect((await putPlan(id, { id, plan: PLAN })).status).toBe(200);                   // повтор безвреден
      await withKey(async () => {
        expect((await getPlan(id, null)).status).toBe(404);
        expect((await getPlan(id, "X".repeat(40))).status).toBe(404);
        const r = await getPlan(id, OWN);
        expect(r.status).toBe(200);
        expect(r.headers.get("content-type")).toContain("application/json");
        expect(await r.json()).toEqual({ ...PLAN, name: "План квартиры" });              // заголовок в просмотрщике — наш, не английское описание агента
        expect(await (await getPlan(id, OWN, "en")).json()).toEqual({ ...PLAN, name: "Apartment plan" });
        expect(await (await getPlan(id, OWN, "xx")).json()).toEqual({ ...PLAN, name: "План квартиры" });
        expect(JSON.parse(await fs.readFile(path.join(c().dir, `${id}.plan.json`), "utf8"))).toEqual(PLAN);   // файл не тронут
        expect((await summary(id)).hasPlan).toBe(true);
      });
      await c().pg`update trial_jobs set result_expires_at = now() - interval '1 minute' where id = ${id}`;
      expect((await putPlan(id, { id, plan: PLAN })).status).toBe(410);
    });

    it("план уходит вместе с результатом; план-сирота старше часа убирается, свой — нет", async () => {
      const id = await done();
      await putPlan(id, { id, plan: PLAN });
      const orphan = path.join(c().dir, `${"P".repeat(22)}.plan.json`);
      await fs.writeFile(orphan, "{}");
      const old = new Date(Date.now() - 2 * 3_600_000);
      for (const f of [orphan, path.join(c().dir, `${id}.plan.json`)]) await fs.utimes(f, old, old);
      const { runRetention } = await import("@/modules/retention/run");
      await runRetention();
      let names = await fs.readdir(c().dir);
      expect(names).toContain(`${id}.plan.json`);
      expect(names).not.toContain(`${"P".repeat(22)}.plan.json`);
      const { trialRetention } = await import("@/lib/trial/retention");
      const { db } = await import("@/lib/db");
      await c().pg`update trial_jobs set expires_at = now() - interval '1 minute', result_expires_at = now() - interval '1 minute' where id = ${id}`;
      await db().transaction((tx) => trialRetention(tx, new Date()));
      names = await fs.readdir(c().dir);
      expect(names.filter((n) => n.startsWith(id))).toEqual([]);
      await withKey(async () => { expect((await getPlan(id, OWN)).status).toBe(404); });
    });
  });
}
