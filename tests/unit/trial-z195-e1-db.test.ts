import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { validPng as png } from "./_trial-helpers";
import {
  TRIAL_ONLINE_API_AFTER_SEC, TRIAL_QUEUE_API_FROM_SEC, TRIAL_QUEUE_FAIL_SEC, TRIAL_WAIT_CAP_QUEUE_MIN,
} from "@/lib/trial/config";
import { jobSpeed, queueLate, retryClamp, vyzovOf } from "@/lib/trial/vyzyvalshchik";

// Z195-Э1 (план vyzyvalshchik-01, владелец TG 540): серверные сроки online/queue на ИСКУССТВЕННОМ ВРЕМЕНИ — возраст задания задаётся сдвигом `created_at`, платных вызовов и сети нет.
//   • чистые функции сроков — на заданных секундах (границы 2 мин, 23 ч, 24 ч);
//   • claim отдаёт воркеру режим и возраст (только при включённом API); выкл — ответ как на origin/main;
//   • повтор ждущего задания не перешагивает границу срока (серверный таймер);
//   • queue 24 ч: отказ с возвратом ровно один (не взято / идёт работа / повторные claim и failJob);
//   • «начатое» — по `started_at`: queue после `waiting_capacity` и после таблицы комнат сохраняет приоритет перед online и людьми.
// Гоняется только при TEST_DATABASE_URL (CI — job с сервисом postgres), иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `z195-e1-${process.pid}`);
const M = 60;
const H = 3600;

describe("Z195-Э1: сроки на чистых числах", () => {
  it("режим задания: человек — human, партнёр — его режим, пусто — online", () => {
    expect(jobSpeed(false, null)).toBe("human");
    expect(jobSpeed(false, "queue")).toBe("human");
    expect(jobSpeed(true, "queue")).toBe("queue");
    expect(jobSpeed(true, "online")).toBe("online");
    expect(jobSpeed(true, null)).toBe("online");
  });

  it("границы: 2 мин у online/человека; 23 ч и 24 ч у queue", () => {
    expect([TRIAL_ONLINE_API_AFTER_SEC, TRIAL_QUEUE_API_FROM_SEC, TRIAL_QUEUE_FAIL_SEC, TRIAL_WAIT_CAP_QUEUE_MIN]).toEqual([120, 23 * H, 24 * H, 24 * 60]);
    expect(vyzovOf("online", 30, null)).toEqual({ speed: "online", ageSec: 30, startedAgoSec: null, apiInSec: 90, failInSec: null });
    expect(vyzovOf("human", 500, 20)).toMatchObject({ apiInSec: 0, failInSec: null, startedAgoSec: 20 });
    expect(vyzovOf("queue", 10 * H, 0)).toMatchObject({ apiInSec: 13 * H, failInSec: 14 * H });
    expect(vyzovOf("queue", 23 * H + 1, 0)).toMatchObject({ apiInSec: 0, failInSec: 3599 });
    expect(vyzovOf("queue", 25 * H, 0)).toMatchObject({ apiInSec: 0, failInSec: 0 });
  });

  it("queue с 23-го часа — в очереди уже не «последнее»", () => {
    expect(queueLate("queue", 23 * H - 1)).toBe(false);
    expect(queueLate("queue", 23 * H)).toBe(true);
    expect(queueLate("online", 30 * H)).toBe(false);
  });

  it("повтор не перешагивает границу: online → 2 мин; queue → 23 ч и 24 ч; минимум 1 с", () => {
    expect(retryClamp("online", 30, 1800)).toBe(90);
    expect(retryClamp("human", 119, 1800)).toBe(1);
    expect(retryClamp("online", 120, 1800)).toBe(1800);                                  // граница позади — как просил воркер
    expect(retryClamp("online", 30, 20)).toBe(20);                                       // воркер просил меньше — его срок
    expect(retryClamp("queue", 10 * H, 7200)).toBe(7200);
    expect(retryClamp("queue", 22 * H + 59 * M + 30, 7200)).toBe(30);                    // не позже 23-го часа
    expect(retryClamp("queue", 23 * H + 30 * M, 7200)).toBe(30 * M);                     // не позже 24 ч
    expect(retryClamp("queue", 24 * H + 5, 1800)).toBe(1800);
  });
});

type Lib = {
  keys: typeof import("@/lib/partner-api/keys");
  limit: typeof import("@/lib/partner-api/limit");
  repo: typeof import("@/lib/trial/repo-worker");
  komnaty: typeof import("@/lib/trial/repo-komnaty");
  plans: typeof import("@/app/api/partner/v1/plans/route");
  upload: typeof import("@/app/api/trial/route");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let ip = 0;
let hip = 0;

const cell = (v: number | null) => ({ v, yellow: false, why: null, src: v === null ? null : "plan" });
const DOC = {
  v: 1, title: ["Вот что удалось найти на плане.", "Для продолжения нажмите Далее."], cols: ["Комната", "Длина", "Ширина", "Площадь"], note: null, empty: null,
  rows: [{ n: 0, name: "Кухня", outside: false, cells: { dlina: cell(3.2), shirina: cell(3), ploshchad: cell(9.6) } }],
  total: { name: "Общая площадь (без балкона и лоджии)", cell: cell(41), living: null }, asks: [],
};

async function partner(id: string, speed: "online" | "queue"): Promise<string> {
  await pg`insert into partners (id, name, speed, stopped) values (${id}, ${id}, ${speed}, false)`;
  const k = L.keys.newApiKey("test");
  await pg`insert into partner_keys (key_hash, partner_id, scopes) values (${k.hash}, ${id}, ${["api"]})`;
  await L.limit.topup(id, "test", 20);
  return k.key;
}

async function partnerJob(key: string, ref: string, ageSec: number): Promise<string> {
  const fd = new FormData();
  fd.append("externalRef", ref);
  fd.append("file", new Blob([new Uint8Array(png(2048 + ++ip))]), "plan.png");
  const r = await L.plans.POST(new Request("http://app/api/partner/v1/plans", {
    method: "POST", body: fd, headers: { authorization: `Bearer ${key}`, "x-forwarded-for": `10.2.${Math.floor(ip / 200)}.${ip % 200}` },
  }));
  expect(r.status).toBe(201);
  const { id } = (await r.json()) as { id: string };
  await age(id, ageSec);
  return id;
}

async function humanJob(): Promise<string> {
  const fd = new FormData();
  fd.append("consent", "yes");
  fd.append("file", new Blob([new Uint8Array(png(5100 + ++hip))]), "plan.png");
  const up = await L.upload.POST(new Request("http://app/api/trial", { method: "POST", body: fd, headers: { "x-forwarded-for": `10.9.9.${20 + hip}` } }));
  expect(up.status).toBe(201);
  return ((await up.json()) as { id: string }).id;
}

/** Искусственное время: задание принято `sec` секунд назад (и ждёт воркера сейчас). */
const age = (id: string, sec: number) => pg`update trial_jobs set created_at = now() - make_interval(secs => ${sec}), next_run_at = now() - interval '1 second' where id = ${id}`;
const row = async (id: string) => (await pg`select status, attempt, error_code, error_detail, started_at, waiting_since from trial_jobs where id = ${id}`)[0]!;
const ledger = async (id: string) => (await pg`select kind from partner_limit_ledger where job_id = ${id} order by id`).map((r) => r.kind as string);
const retryIn = async (id: string) => Number((await pg`select extract(epoch from next_run_at - now()) as s from trial_jobs where id = ${id}`)[0]!.s);
const take = (w: string, lane?: "partner") => L.repo.claim(w, lane);
const wait = (j: { id: string; attempt: number; leaseToken: string }, retryAfterSec: number) =>
  L.repo.failJob({ id: j.id, attempt: j.attempt, leaseToken: j.leaseToken, code: "waiting_capacity", retryable: true, retryAfterSec, detail: "лимит подписки" });

describe.skipIf(!URL)("Z195-Э1: сервер (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    process.env.PARTNER_API = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) {
        await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
      }
    });
    L = {
      keys: await import("@/lib/partner-api/keys"),
      limit: await import("@/lib/partner-api/limit"),
      repo: await import("@/lib/trial/repo-worker"),
      komnaty: await import("@/lib/trial/repo-komnaty"),
      plans: await import("@/app/api/partner/v1/plans/route"),
      upload: await import("@/app/api/trial/route"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  beforeEach(async () => {
    process.env.PARTNER_API = "1";
    await pg`delete from partner_webhook_outbox`;
    await pg`delete from partner_limit_ledger`;
    await pg`delete from trial_jobs`;
    await pg`delete from partner_keys where 'api' = any(scopes)`;
    await pg`delete from partners`;
    await pg`delete from rate_limits where key like 'partner-api%'`;
    await pg`delete from rate_limits where key like 'trial:ip%:10.9.9.%'`;
    await fs.rm(DIR, { recursive: true, force: true });
    await fs.mkdir(DIR, { recursive: true });
  });

  afterAll(async () => {
    await pg?.end();
    await dbLock?.release();
    await fs.rm(DIR, { recursive: true, force: true });
    delete process.env.DATABASE_URL;
    delete process.env.PARTNER_API;
  });

  it("claim отдаёт воркеру режим и возраст: online 50 с, queue 10 ч, человек; API выключен — поля нет, ответ как на origin/main", async () => {
    const kOn = await partner("p-on", "online");
    const kQ = await partner("p-q", "queue");
    const o = await partnerJob(kOn, "o", 50);
    const q = await partnerJob(kQ, "q", 10 * H);
    const a = await take("papi-w", "partner");
    expect(a?.id).toBe(o);
    expect(a?.vyzov).toMatchObject({ speed: "online", startedAgoSec: 0, failInSec: null });
    expect(a!.vyzov!.ageSec).toBeGreaterThanOrEqual(50);
    expect(a!.vyzov!.ageSec).toBeLessThan(55);
    expect(a!.vyzov!.apiInSec).toBeLessThanOrEqual(70);
    expect(a!.vyzov!.apiInSec).toBeGreaterThan(60);
    const b = await take("papi-w", "partner");
    expect(b?.id).toBe(q);
    expect(b?.vyzov).toMatchObject({ speed: "queue" });
    expect(b!.vyzov!.apiInSec).toBeGreaterThan(13 * H - 10);
    expect(b!.vyzov!.failInSec).toBeGreaterThan(14 * H - 10);
    const h = await humanJob();
    expect((await take("dev-w"))?.vyzov).toMatchObject({ speed: "human", apiInSec: expect.any(Number) });
    expect(h).toBeTruthy();
    // выключен: ни `partner`, ни `vyzov` — тест «/try как было» сверяет те же ключи
    delete process.env.PARTNER_API;
    await age(h, 0);
    await pg`update trial_jobs set status = 'queued', lease_until = null, lease_token = null, attempt = 0 where id = ${h}`;
    const off = await take("dev-w");
    expect(off?.id).toBe(h);
    expect(Object.keys(off!)).not.toContain("vyzov");
    expect(Object.keys(off!)).not.toContain("partner");
  });

  it("серверный таймер: повтор ждущего задания не перешагивает границу — online 2 мин, queue 23 ч и 24 ч", async () => {
    const kOn = await partner("p-on", "online");
    const kQ = await partner("p-q", "queue");
    const near = (x: number, want: number) => { expect(x).toBeGreaterThan(want - 4); expect(x).toBeLessThanOrEqual(want + 1); };
    const run = async (key: string, ref: string, ageSec: number, ask: number) => {
      const id = await partnerJob(key, ref, ageSec);
      const j = await take("papi-w", "partner");
      expect(j?.id).toBe(id);
      expect(await wait(j!, ask)).toBe("queued");
      return id;
    };
    near(await retryIn(await run(kOn, "o1", 30, 1800)), 90);                       // 1-я минута: повтор к границе 2 мин, не через 30 мин
    near(await retryIn(await run(kOn, "o2", 200, 1800)), 1800);                      // граница позади — как просил воркер
    near(await retryIn(await run(kQ, "q1", 10 * H, 7200)), 7200);
    near(await retryIn(await run(kQ, "q2", 22 * H + 59 * M + 30, 7200)), 30);        // не перешагнуть 23-й час
    near(await retryIn(await run(kQ, "q3", 23 * H + 30 * M, 7200)), 30 * M);         // не позже 24 ч
  });

  it("queue 24 ч, ждёт воркера: claim задание не отдаёт, оно закрыто stale, возврат ровно один (повторные claim и failJob его не множат)", async () => {
    const kQ = await partner("p-q", "queue");
    const id = await partnerJob(kQ, "late", 24 * H + 60);
    expect(await ledger(id)).toEqual(["reserve"]);
    expect(await take("papi-w", "partner")).toBeNull();
    expect(await row(id)).toMatchObject({ status: "failed", error_code: "stale" });
    expect((await row(id)).error_detail).toMatch(/24 ч/);
    expect(await ledger(id)).toEqual(["reserve", "refund"]);
    expect(await take("papi-w", "partner")).toBeNull();
    expect(await L.limit.settleAll()).toBe(0);                                         // догоняющий расчёт второго возврата не делает
    expect(await ledger(id)).toEqual(["reserve", "refund"]);
    const ok = await partnerJob(kQ, "fresh", 23 * H + 59 * M);                         // моложе суток — отдаём как обычно
    expect((await take("papi-w", "partner"))?.id).toBe(ok);
  });

  it("queue 24 ч, воркер вернулся с waiting_capacity: отказ stale по приёму (а не по waiting_since), возврат один", async () => {
    const kQ = await partner("p-q", "queue");
    const id = await partnerJob(kQ, "q", 23 * H + 59 * M);
    const j = await take("papi-w", "partner");
    expect(j?.id).toBe(id);
    expect(await wait(j!, 60)).toBe("queued");                                         // waiting_since только что поставлен — по старому правилу отказа ещё сутки
    await pg`update trial_jobs set created_at = now() - interval '24 hours 2 minutes', next_run_at = now() where id = ${id}`;
    const j2 = await take("papi-w", "partner");
    expect(j2).toBeNull();                                                              // claim сам закрыл срок
    expect(await row(id)).toMatchObject({ status: "failed", error_code: "stale" });
    expect(await ledger(id)).toEqual(["reserve", "refund"]);
    // а идущее задание (аренда живая) claim не трогает: сутки вышли посреди работы — воркер сдаёт waiting_capacity → отказ и один возврат
    const kQ2 = await partner("p-q2", "queue");
    const id2 = await partnerJob(kQ2, "q2", 23 * H + 59 * M);
    const r = await take("papi-w", "partner");
    expect(r?.id).toBe(id2);
    await pg`update trial_jobs set created_at = now() - interval '24 hours 5 minutes' where id = ${id2}`;
    expect(await take("papi-w", "partner")).toBeNull();
    expect(await row(id2)).toMatchObject({ status: "running" });
    expect(await wait(r!, 60)).toEqual({ waitCap: 1440 });
    expect(await ledger(id2)).toEqual(["reserve", "refund"]);
    expect(await wait(r!, 60)).toBe("lease_lost");                                      // повтор — аренды уже нет, второго возврата нет
    expect(await ledger(id2)).toEqual(["reserve", "refund"]);
  });

  it("24 ч во время работы — результат цел: готовый план принят и списан, а не потерян", async () => {
    const kQ = await partner("p-q", "queue");
    const id = await partnerJob(kQ, "work", 23 * H + 59 * M);
    const j = await take("papi-w", "partner");
    await pg`update trial_jobs set created_at = now() - interval '24 hours 10 minutes' where id = ${id}`;
    expect(await take("papi-w", "partner")).toBeNull();
    expect(await row(id)).toMatchObject({ status: "running" });
    const r = await L.repo.acceptResult({ id, attempt: j!.attempt, leaseToken: j!.leaseToken, furniture: true }, JSON.stringify({ ok: true }), "h".repeat(64));
    expect(r).toBe("ok");
    expect(await row(id)).toMatchObject({ status: "done" });
    expect(await ledger(id)).toEqual(["reserve", "charge"]);
  });

  it("«начатое» — по started_at: queue после waiting_capacity и после таблицы комнат идёт раньше нового online и при ждущем человеке", async () => {
    const kOn = await partner("p-on", "online");
    const kQ = await partner("p-q", "queue");
    const q1 = await partnerJob(kQ, "q1", 5 * H);
    const c1 = await take("papi-w", "partner");                                         // людей нет — queue сразу
    expect(c1?.id).toBe(q1);
    expect(await wait(c1!, 1)).toBe("queued");                                           // waiting_capacity возвращает попытку: attempt = 0, но started_at поставлен
    expect(await row(q1)).toMatchObject({ attempt: 0, status: "queued" });
    expect((await row(q1)).started_at).not.toBeNull();
    await pg`update trial_jobs set next_run_at = now() - interval '1 second' where id = ${q1}`;
    const o1 = await partnerJob(kOn, "o1", 10);
    const h1 = await humanJob();
    expect((await take("papi-w", "partner"))?.id).toBe(q1);                              // (−) по attempt > 0 было бы o1, а при ждущем человеке queue не брали бы вовсе
    expect((await take("papi-w", "partner"))?.id).toBe(o1);
    expect((await take("dev-w"))?.id).toBe(h1);

    // после таблицы комнат: задание партнёра идёт «Далее» автоматически, попытка возвращается (attempt − 1)
    const q2 = await partnerJob(kQ, "q2", 6 * H);
    const c2 = await take("papi-w", "partner");
    expect(c2?.id).toBe(q2);
    expect(await L.komnaty.acceptWorkerKomnaty({ id: q2, attempt: c2!.attempt, leaseToken: c2!.leaseToken }, DOC as never, false)).toEqual({ ok: true });
    expect(await row(q2)).toMatchObject({ attempt: 0, status: "queued" });
    const o2 = await partnerJob(kOn, "o2", 10);
    const h2 = await humanJob();
    expect((await take("papi-w", "partner"))?.id).toBe(q2);                               // начатое — первым и при ждущем человеке
    expect((await take("papi-w", "partner"))?.id).toBe(o2);
    expect((await take("dev-w"))?.id).toBe(h2);
  });

  it("queue с 23-го часа не ждёт, пока освободятся люди: последняя попытка по API не остаётся без воркера", async () => {
    const kQ = await partner("p-q", "queue");
    const fresh = await partnerJob(kQ, "fresh", 3 * H);
    const late = await partnerJob(kQ, "late", 23 * H + 5 * M);
    const h = await humanJob();
    expect((await take("papi-w", "partner"))?.id).toBe(late);                             // (−) без правки людей ждали бы вечно: queue брали только когда людей нет
    expect(await take("papi-w", "partner")).toBeNull();                                   // свежее queue по-прежнему ждёт человека
    expect((await take("dev-w"))?.id).toBe(h);
    expect((await take("papi-w", "partner"))?.id).toBe(fresh);
  });
});
