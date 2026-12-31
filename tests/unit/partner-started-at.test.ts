import { promises as fs, readFileSync } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { validPng as png } from "./_trial-helpers";
import { partnerPlanView } from "@/contracts/partner-api";

// Z3476 (план Астры №094): `startedAt` в ответе GET /plans/{id} — «поле есть в очереди, в работе и после завершения, формат по ADR-0591».
// Часть М — без базы: договор и места в коде. Часть Б — на настоящей пустой Postgres (TEST_DATABASE_URL, иначе пропускается): три состояния задания, повтор после сбоя не сдвигает время.

const ISO_MS_Z = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/;          // как `iso()` в lib/trial/sql.ts: UTC, миллисекунды, Z
const base = { id: "a", externalRef: "r", status: "queued", error: null, createdAt: "2026-12-30T10:00:00.000Z", finishedAt: null, expiresAt: null, tourUrl: null, furniture: null };

describe("startedAt: договор и код (без базы)", () => {
  it("поле обязательно: строка со временем или null; без него — красный", () => {
    expect(partnerPlanView.safeParse({ ...base, startedAt: null }).success).toBe(true);
    expect(partnerPlanView.safeParse({ ...base, startedAt: "2026-12-30T10:00:05.123Z" }).success).toBe(true);
    expect(partnerPlanView.safeParse(base).success).toBe(false);                                  // нет поля вовсе
    expect(partnerPlanView.safeParse({ ...base, startedAt: undefined }).success).toBe(false);
    expect(partnerPlanView.safeParse({ ...base, startedAt: 1767002405123 }).success).toBe(false); // не число
    expect(partnerPlanView.safeParse({ ...base, startedAt: null, startedBy: "w1" }).success).toBe(false);  // закрытый список: лишнего не отдаём
  });

  it("ручка отдаёт startedAt из started_at задания, а выборка приводит его к ISO в UTC, как createdAt и finishedAt", () => {
    const route = readFileSync(path.join(process.cwd(), "app/api/partner/v1/plans/[id]/route.ts"), "utf8");
    expect(route).toMatch(/startedAt:\s*j\.started_at/);
    const repo = readFileSync(path.join(process.cwd(), "lib/partner-api/repo.ts"), "utf8");
    expect(repo).toMatch(/iso\(sql`j\.started_at`\)\}\s+as started_at/);
    expect(repo).toMatch(/iso\(sql`j\.created_at`\)\}\s+as created_at/);
  });
});

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `partner-started-at-${process.pid}`);

describe.skipIf(!URL)("startedAt: очередь → в работе → готово (real postgres)", () => {
  let pg: ReturnType<typeof postgresT>;
  let dbLock: TrialDbLock | undefined;
  type Lib = {
    keys: typeof import("@/lib/partner-api/keys");
    limit: typeof import("@/lib/partner-api/limit");
    repo: typeof import("@/lib/trial/repo-worker");
    plans: typeof import("@/app/api/partner/v1/plans/route");
    plan: typeof import("@/app/api/partner/v1/plans/[id]/route");
  };
  let L: Lib;
  let ip = 0;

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
      plans: await import("@/app/api/partner/v1/plans/route"),
      plan: await import("@/app/api/partner/v1/plans/[id]/route"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  beforeEach(async () => {
    await pg`delete from partner_webhook_outbox`;
    await pg`delete from partner_limit_ledger`;
    await pg`delete from trial_jobs`;
    await pg`delete from partner_keys where 'api' = any(scopes)`;
    await pg`delete from partners`;
    await pg`delete from rate_limits where key like 'partner-api%'`;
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

  async function partner(id: string): Promise<string> {
    await pg`insert into partners (id, name, speed, stopped) values (${id}, ${id}, 'online', false)`;
    const k = L.keys.newApiKey("test");
    await pg`insert into partner_keys (key_hash, partner_id, scopes) values (${k.hash}, ${id}, ${["api"]})`;
    await L.limit.topup(id, "test", 5);
    return k.key;
  }
  async function create(key: string, ref: string): Promise<string> {
    const fd = new FormData();
    fd.append("externalRef", ref);
    fd.append("file", new Blob([new Uint8Array(png(2048))]), "plan.png");
    const r = await L.plans.POST(new Request("http://app/api/partner/v1/plans", { method: "POST", body: fd, headers: { authorization: `Bearer ${key}`, "x-forwarded-for": `10.2.${Math.floor(++ip / 200)}.${ip % 200}` } }));
    expect(r.status).toBe(201);
    return ((await r.json()) as { id: string }).id;
  }
  const view = async (key: string, id: string) =>
    (await (await L.plan.GET(new Request("http://app/x", { headers: { authorization: `Bearer ${key}` } }), { params: Promise.resolve({ id }) })).json()) as Record<string, unknown>;
  const ms = (v: unknown) => new Date(String(v)).getTime();

  it("в очереди — поле есть и равно null; в работе — время в формате ADR-0591; после завершения — то же время, не позже finishedAt", async () => {
    const key = await partner("p-sa");
    const id = await create(key, "ref-1");

    const q = await view(key, id);
    expect(q.status).toBe("queued");
    expect(Object.keys(q)).toContain("startedAt");                         // поле ВСЕГДА есть в ответе
    expect(q.startedAt).toBeNull();

    const c = await L.repo.claim("sa-w", "partner");
    expect(c?.id).toBe(id);
    const run = await view(key, id);
    expect(run.status).toBe("running");
    expect(run.startedAt).toMatch(ISO_MS_Z);
    expect(ms(run.startedAt)).toBeGreaterThanOrEqual(ms(run.createdAt));    // не раньше создания
    expect(run.finishedAt).toBeNull();

    expect(await L.repo.acceptResult({ id: c!.id, attempt: c!.attempt, leaseToken: c!.leaseToken }, JSON.stringify({ version: 1 }), "f".repeat(64))).toBe("ok");
    const done = await view(key, id);
    expect(done.status).toBe("ready");
    expect(done.startedAt).toBe(run.startedAt);                            // время взятия не меняется после завершения
    expect(done.finishedAt).toMatch(ISO_MS_Z);
    expect(ms(done.startedAt)).toBeLessThanOrEqual(ms(done.finishedAt));
    expect(partnerPlanView.safeParse(done).success).toBe(true);
  });

  it("повтор после сбоя не сдвигает startedAt: снова в очереди — время прежнее, второй захват его не меняет", async () => {
    const key = await partner("p-sb");
    const id = await create(key, "ref-2");
    const c1 = await L.repo.claim("sa-w", "partner");
    const first = (await view(key, id)).startedAt;
    expect(first).toMatch(ISO_MS_Z);
    expect(await L.repo.failJob({ id: c1!.id, attempt: c1!.attempt, leaseToken: c1!.leaseToken, code: "waiting_capacity", retryable: true, retryAfterSec: 600 })).toBe("queued");
    const back = await view(key, id);
    expect(back.status).toBe("queued");
    expect(back.startedAt).toBe(first);                                    // задание вернулось в очередь, но «когда взяли в первый раз» помнит
    await pg`update trial_jobs set next_run_at = now() where id = ${id}`;
    await new Promise((r) => setTimeout(r, 30));                          // чтобы второй захват отличался от первого по времени
    const c2 = await L.repo.claim("sa-w", "partner");
    expect(c2?.id).toBe(id);
    expect((await view(key, id)).startedAt).toBe(first);
  });

  it("чужой ключ startedAt чужого задания не видит (404), своё — видит", async () => {
    const k1 = await partner("p-sc1");
    const k2 = await partner("p-sc2");
    const id = await create(k1, "ref-3");
    await L.repo.claim("sa-w", "partner");
    expect((await view(k1, id)).startedAt).toMatch(ISO_MS_Z);
    expect(await view(k2, id)).toEqual({ error: "not_found", message: "нет такой планировки" });
  });
});
