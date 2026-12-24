import { describe, expect, it } from "vitest";
import type postgresT from "postgres";

// Потолок ожидания мощности (Z120 шаг 4, совет 23.12 § 5 п. 4) на НАСТОЯЩЕЙ Postgres: `waiting_capacity` попытку не тратит, но от первого возврата
// (`waiting_since`) не дольше `trialWaitCapMin` (30 мин; у партнёров «за сутки» — 24 ч) — дальше задание закрыто честным отказом `stale` с причиной ожидания в `error_detail`,
// ручка `fail` отвечает воркеру меткой `potolok: "ozhidanie"` (по ней — тревога директору). Подключается внутрь `describe` trial-claim.test.ts.

type Ctx = {
  pg: ReturnType<typeof postgresT>;
  repo: typeof import("@/lib/trial/repo-worker");
  seed: () => Promise<{ id: string }>;
  token: string;
};

export function ozhidanieDbTests(c: () => Ctx): void {
  describe("потолок ожидания мощности (waiting_capacity)", () => {
    const row = async (id: string) => (await c().pg`select status, attempt, error_code, error_detail, waiting_since from trial_jobs where id = ${id}`)[0]!;
    const claim = async (id: string) => {
      await c().pg`update trial_jobs set next_run_at = now() where id = ${id}`;
      const a = (await c().repo.claim("w1"))!;
      expect(a.id).toBe(id);
      return { id, attempt: a.attempt, leaseToken: a.leaseToken };
    };
    const zhdat = (f: { id: string; attempt: number; leaseToken: string }, detail = "лимит подписки: все учётки на нуле") =>
      c().repo.failJob({ ...f, code: "waiting_capacity", retryable: true, retryAfterSec: 1, detail });
    const postFail = async (body: object) => {
      const { POST } = await import("@/app/api/trial/worker/fail/route");
      const r = await POST(new Request("http://app/api/trial/worker/fail", {
        method: "POST", headers: { authorization: `Bearer ${c().token}`, "content-type": "application/json" }, body: JSON.stringify(body),
      }));
      return { status: r.status, body: (await r.json()) as Record<string, unknown> };
    };

    it("первый возврат ставит waiting_since, следующие его не сдвигают; попытка не тратится", async () => {
      const { id } = await c().seed();
      expect(await zhdat(await claim(id))).toBe("queued");
      const first = (await row(id)).waiting_since as Date;
      expect(first).toBeInstanceOf(Date);
      expect(await row(id)).toMatchObject({ status: "queued", attempt: 0, error_code: null });
      await c().pg`update trial_jobs set waiting_since = now() - interval '10 minutes' where id = ${id}`;
      const back = (await row(id)).waiting_since as Date;
      expect(await zhdat(await claim(id))).toBe("queued");
      expect(((await row(id)).waiting_since as Date).getTime()).toBe(back.getTime());
    });

    it("дольше 30 мин — честный отказ stale с причиной, не timeout; попытки есть, а в очередь не возвращается", async () => {
      const { id } = await c().seed();
      expect(await zhdat(await claim(id))).toBe("queued");
      await c().pg`update trial_jobs set waiting_since = now() - interval '31 minutes' where id = ${id}`;
      expect(await zhdat(await claim(id), "API Vercel: нет денег (402)")).toEqual({ waitCap: 30 });
      const r = await row(id);
      expect(r).toMatchObject({ status: "failed", error_code: "stale" });
      expect(r.error_detail).toBe("ждало мощности дольше 30 мин: API Vercel: нет денег (402)");
    });

    it("29 мин — ещё ждём; потолок берётся из TRIAL_WAIT_CAP_MIN", async () => {
      const { id } = await c().seed();
      expect(await zhdat(await claim(id))).toBe("queued");
      await c().pg`update trial_jobs set waiting_since = now() - interval '29 minutes' where id = ${id}`;
      expect(await zhdat(await claim(id))).toBe("queued");
      expect(await c().repo.failJob({ ...(await claim(id)), code: "waiting_capacity", retryable: true, retryAfterSec: 1 }, { ...process.env, TRIAL_WAIT_CAP_MIN: "20" }))
        .toEqual({ waitCap: 20 });
      expect(await row(id)).toMatchObject({ status: "failed", error_code: "stale", error_detail: "ждало мощности дольше 20 мин: без причины" });
    });

    it("прочий сбой потолком ожидания не закрывается: повторяемый идёт в очередь, waiting_since не трогает", async () => {
      const { id } = await c().seed();
      expect(await zhdat(await claim(id))).toBe("queued");
      await c().pg`update trial_jobs set waiting_since = now() - interval '2 hours' where id = ${id}`;
      const was = ((await row(id)).waiting_since as Date).getTime();
      const f = await claim(id);
      expect(await c().repo.failJob({ ...f, code: "vlm_error", retryable: true, retryAfterSec: 1 })).toBe("queued");
      expect(await row(id)).toMatchObject({ status: "queued", attempt: 1, error_code: "vlm_error" });
      expect(((await row(id)).waiting_since as Date | null)?.getTime()).toBe(was);   // отсчёт ожидания прочий сбой не сбрасывает и не сдвигает
    });

    it("партнёр «за сутки» (partner_speed = queue): потолок 24 ч, не 30 мин; «онлайн» — 30 мин (Z120 ❓2)", async () => {
      const { id } = await c().seed();
      await c().pg`update trial_jobs set partner_speed = 'queue' where id = ${id}`;
      expect(await zhdat(await claim(id))).toBe("queued");
      await c().pg`update trial_jobs set waiting_since = now() - interval '23 hours 50 minutes' where id = ${id}`;
      expect(await zhdat(await claim(id))).toBe("queued");                                     // 30 мин давно прошли — у «за сутки» ещё ждём
      expect(await row(id)).toMatchObject({ status: "queued", attempt: 0, error_code: null });
      await c().pg`update trial_jobs set waiting_since = now() - interval '24 hours 1 minute' where id = ${id}`;
      expect(await c().repo.failJob({ ...(await claim(id)), code: "waiting_capacity", retryable: true, retryAfterSec: 1 }, { ...process.env, TRIAL_WAIT_CAP_MIN: "20" }))
        .toEqual({ waitCap: 1440 });                                                            // TRIAL_WAIT_CAP_MIN «за сутки» не укорачивает
      expect(await row(id)).toMatchObject({ status: "failed", error_code: "stale", error_detail: "ждало мощности дольше 1440 мин: без причины" });

      const { id: on } = await c().seed();
      await c().pg`update trial_jobs set partner_speed = 'online' where id = ${on}`;
      expect(await zhdat(await claim(on))).toBe("queued");
      await c().pg`update trial_jobs set waiting_since = now() - interval '31 minutes' where id = ${on}`;
      expect(await zhdat(await claim(on))).toEqual({ waitCap: 30 });
    });

    it("ручка fail: потолок → {status: failed, potolok: ozhidanie, minut}; обычный возврат — без метки; у «за сутки» minut = 1440", async () => {
      const { id } = await c().seed();
      const a = await claim(id);
      expect(await postFail({ ...a, code: "waiting_capacity", retryable: true, retryAfterSec: 1, detail: "позже" }))
        .toEqual({ status: 200, body: { ok: true, status: "queued" } });
      await c().pg`update trial_jobs set waiting_since = now() - interval '45 minutes' where id = ${id}`;
      const b = await claim(id);
      expect(await postFail({ ...b, code: "waiting_capacity", retryable: true, retryAfterSec: 1, detail: "позже" }))
        .toEqual({ status: 200, body: { ok: true, status: "failed", potolok: "ozhidanie", minut: 30 } });
      expect(await postFail({ ...b, code: "waiting_capacity", retryable: true })).toMatchObject({ status: 409 });   // задание закрыто — аренды нет

      const { id: q } = await c().seed();
      await c().pg`update trial_jobs set partner_speed = 'queue' where id = ${q}`;
      expect(await postFail({ ...(await claim(q)), code: "waiting_capacity", retryable: true, retryAfterSec: 1 })).toMatchObject({ body: { status: "queued" } });
      await c().pg`update trial_jobs set waiting_since = now() - interval '25 hours' where id = ${q}`;
      expect(await postFail({ ...(await claim(q)), code: "waiting_capacity", retryable: true, retryAfterSec: 1 }))
        .toEqual({ status: 200, body: { ok: true, status: "failed", potolok: "ozhidanie", minut: 1440 } });
    });
  });
}
