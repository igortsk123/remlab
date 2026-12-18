import { describe, expect, it } from "vitest";
import type postgresT from "postgres";

// Очередь сервера для суточного потолка /try (Z75, директор 18.12 ❓7) на НАСТОЯЩЕЙ Postgres: `GET /api/trial/worker/queue` отдаёт, сколько заданий ждёт воркера
// (queued, в том числе отложенный повтор; running с истёкшей арендой), и не считает идущие (аренда жива — их знает сам воркер) и готовые/упавшие;
// без Bearer воркера — отказ. Подключается внутрь `describe` trial-claim.test.ts (тот чистит таблицы перед каждым тестом).

type Ctx = {
  pg: ReturnType<typeof postgresT>;
  repo: typeof import("@/lib/trial/repo-worker");
  seed: () => Promise<{ id: string }>;
  token: string;
};

export function queueDbTests(c: () => Ctx): void {
  describe("очередь для суточного потолка (GET /api/trial/worker/queue)", () => {
    const ask = async (auth = true) => {
      const { GET } = await import("@/app/api/trial/worker/queue/route");
      const r = await GET(new Request("http://app/api/trial/worker/queue", { headers: auth ? { authorization: `Bearer ${c().token}` } : {} }));
      return { status: r.status, body: (await r.json()) as { ok?: boolean; queued?: number } };
    };

    it("считает ждущие воркера, не считает идущие, готовые и упавшие", async () => {
      expect((await ask()).body).toMatchObject({ ok: true, queued: 0 });
      const a = await c().seed();
      const b = await c().seed();
      const d = await c().seed();
      const e = await c().seed();
      const f = await c().seed();
      await c().pg`update trial_jobs set next_run_at = now() + interval '5 minutes' where id = ${b.id}`;                                          // отложенный повтор — всё равно съест прогон
      await c().pg`update trial_jobs set status = 'running', attempt = 1, lease_token = 't', lease_until = now() + interval '1 minute' where id = ${d.id}`;   // идёт: считает воркер
      await c().pg`update trial_jobs set status = 'done' where id = ${e.id}`;
      await c().pg`update trial_jobs set status = 'running', attempt = 1, lease_token = 'u', lease_until = now() - interval '1 minute' where id = ${f.id}`; // аренда истекла — ждёт нового воркера
      expect(a.id).toBeTruthy();
      expect((await ask()).body.queued).toBe(3);
      await c().pg`update trial_jobs set status = 'failed' where id = ${f.id}`;
      expect((await ask()).body.queued).toBe(2);
    });

    it("без Bearer воркера — отказ", async () => {
      expect((await ask(false)).status).toBeGreaterThanOrEqual(401);
    });
  });
}
