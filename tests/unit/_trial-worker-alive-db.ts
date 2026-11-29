import { describe, expect, it } from "vitest";
import type postgresT from "postgres";

// «Воркер на связи» на НАСТОЯЩЕЙ Postgres (T-try-zhivoy-vorker, владелец TG 2217): пока воркер ведёт задание, claim он не шлёт, и через 30 с
// страница говорила «Наша 3D-машина сейчас занята» о его же прогоне. Правило — одно SQL-условие `workerOnline` (lib/trial/sql.ts): опрос за 30 с
// ИЛИ живая аренда задания/пересборки. Оно же у queueBusy. Очередь: чужое задание идёт — «перед вашим 1», машина на связи.
// Подключается внутрь `describe` файла trial-claim.test.ts (тот чистит таблицы перед каждым тестом).

type Ctx = {
  pg: ReturnType<typeof postgresT>;
  repo: typeof import("@/lib/trial/repo-worker");
  pub: typeof import("@/lib/trial/repo-public");
  seed: () => Promise<{ id: string }>;
};

export function workerAliveDbTests(c: () => Ctx): void {
  const view = async (id: string) => {
    const v = await c().pub.jobView(id);
    if (!v || v === "expired") throw new Error(`нет вида ${id}`);
    return v;
  };
  // воркер опрашивал давно (60 с > 30 с) — по старому правилу «не на связи»
  const silent = (id: string, reason: string | null = null) =>
    c().pg`insert into trial_workers (id, last_seen, version, paused_reason) values (${id}, now() - interval '60 seconds', 'v', ${reason})`;

  describe("воркер на связи (T-try-zhivoy-vorker)", () => {
    it("ведёт задание с живой арендой, claim не шлёт > 30 с — на связи (не «машина занята»)", async () => {
      const { id } = await c().seed();
      expect((await c().repo.claim("wA"))!.id).toBe(id);
      await silent("wA");
      expect(await view(id)).toMatchObject({ status: "running", workerAlive: true });
      // аренда истекла (воркер умер посреди задания) и опроса нет — не на связи
      await c().pg`update trial_jobs set lease_until = now() - interval '1 second' where id = ${id}`;
      expect(await view(id)).toMatchObject({ workerAlive: false });
    });

    it("пересборка (кнопка «Сохранить» С4 / «Обустроить») с живой арендой — тоже на связи", async () => {
      const { id } = await c().seed();
      await c().pg`update trial_jobs set status = 'done', finished_at = now(), lease_until = null where id = ${id}`;
      await c().pg`insert into trial_rebuilds (id, job_id, request_id, rooms, kind, status, attempt, lease_token, lease_until, worker_id, base_version)
        values (${"b".repeat(22)}, ${id}, ${"r".repeat(16)}, '["*"]'::jsonb, 'edit', 'running', 1, ${"t".repeat(32)}, now() + interval '60 seconds', 'wR', 1)`;
      await silent("wR");
      const { id: q } = await c().seed();
      expect(await view(q)).toMatchObject({ status: "queued", workerAlive: true });
    });

    it("нет опроса и нет аренд — не на связи", async () => {
      const { id } = await c().seed();
      expect(await view(id)).toMatchObject({ status: "queued", workerAlive: false });
      await silent("wB");
      expect(await view(id)).toMatchObject({ workerAlive: false });
    });

    it("очередь: чужое задание идёт, моё ждёт — перед вашим 1, машина на связи; «очередь занята» — тем же условием", async () => {
      const { id: a } = await c().seed();
      const { id: b } = await c().seed();
      expect((await c().repo.claim("wQ"))!.id).toBe(a);
      await silent("wQ");
      expect(await view(b)).toMatchObject({ status: "queued", queueAhead: 1, workerAlive: true });
      // тот же воркер притормозил себя стражем очереди Этажей: queue_busy видит его тем же условием «на связи»
      await c().pg`update trial_workers set paused_reason = 'etazhi_queue_busy:cap' where id = 'wQ'`;
      const prev = process.env.TRIAL_READER;
      process.env.TRIAL_READER = "etazhi";
      try {
        expect(await view(b)).toMatchObject({ queueBusy: true });
      } finally {
        if (prev === undefined) delete process.env.TRIAL_READER; else process.env.TRIAL_READER = prev;
      }
    });
  });
}
