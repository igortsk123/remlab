import { promises as fs } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import type postgresT from "postgres";

// Z120 (план устойчивости /try, слабое место 3): «сбой 3D не мешает планировке» на НАСТОЯЩЕЙ Postgres.
// Воркер шлёт план до отказа (`POST …/worker/<id>/plan`, аренда не нужна) → у задания `failed` вид задания говорит `planReady: true`
// → страница отказа показывает «Посмотреть планировку». У идущего и у готового задания поле всегда false (не гоняем stat впустую).
// Подключается внутрь `describe` файла trial-claim.test.ts (тот чистит таблицы перед каждым тестом).

type Ctx = {
  pg: ReturnType<typeof postgresT>;
  repo: typeof import("@/lib/trial/repo-worker");
  pub: typeof import("@/lib/trial/repo-public");
  seed: () => Promise<{ id: string }>;
  dir: string;
};

export function planReadyDbTests(c: () => Ctx): void {
  const view = async (id: string) => {
    const v = await c().pub.jobView(id);
    if (!v || v === "expired") throw new Error(`нет вида ${id}`);
    return v;
  };
  const failIt = async (id: string, code: "pipeline_error" | "no_plan") => {
    const a = await c().repo.claim("wP");
    expect(a!.id).toBe(id);
    expect(await c().repo.failJob({ id, attempt: 1, leaseToken: a!.leaseToken, code, retryable: false })).toBe("failed");
  };
  const putPlan = async (id: string) => {
    const { savePlan } = await import("@/lib/trial/repo-plan");
    expect(await savePlan(id, JSON.stringify({ units: "m", levels: [] }), c().dir)).toEqual({ ok: true });
    expect(await fs.stat(path.join(c().dir, `${id}.plan.json`))).toBeTruthy();
  };

  describe("план при сбое 3D (Z120)", () => {
    it("failed + план на сервере — planReady true; плана нет — false", async () => {
      const { id } = await c().seed();
      await failIt(id, "pipeline_error");
      expect((await view(id)).planReady).toBe(false);          // упало на чтении листа: плана нет — кнопки нет
      await putPlan(id);                                       // воркер успел прислать план (до отказа, аренда не нужна — задание уже failed)
      const v = await view(id);
      expect(v.status).toBe("failed");
      expect(v.planReady).toBe(true);
    });

    it("идущее задание с планом — planReady false (поле только у failed)", async () => {
      const { id } = await c().seed();
      const a = await c().repo.claim("wP");
      expect(a!.id).toBe(id);
      await putPlan(id);
      const v = await view(id);
      expect(v.status).toBe("running");
      expect(v.planReady).toBe(false);
    });
  });
}
