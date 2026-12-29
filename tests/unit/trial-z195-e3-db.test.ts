import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { validPng as png } from "./_trial-helpers";
import { TRIAL_QUEUE_API_FROM_SEC, TRIAL_RESERVE_HOME_SILENT_SEC } from "@/lib/trial/config";
import { isReserveWorkerId } from "@/lib/partner-api/lane";

// Z195-Э3 (план vyzyvalshchik-01 п. 3): запасной исполнитель вне дома (cpu1, имя `rezerv-…`, TRIAL_WORKER_LANE=reserve). Сервер отдаёт ему задание ТОЛЬКО когда дом молчит:
//   ни один не-запасной воркер не опрашивал сервер за TRIAL_RESERVE_HOME_SILENT_SEC и не держит живую аренду; и задание уже ждёт дольше срока дома
//   (online/человек — 2 мин, queue — с 23-го часа). Двойной работы нет: аренда та же, что у дома. Тесты на искусственном времени, платного и сети нет.
//   • «дом отключён» — дом жив/молчит/ведёт долгое задание, возраст задания, queue 23 ч, API партнёров выключен;
//   • «ответ потерян» — тот же результат дважды: один принятый итог, один расчёт;
//   • «аренда потеряна» — дом перехватил задание, запасной со старым токеном: ни удара, ни результата, итог один.
// Гоняется только при TEST_DATABASE_URL, иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `z195-e3-${process.pid}`);
const H = 3600;
const SILENT = TRIAL_RESERVE_HOME_SILENT_SEC;

describe("Z195-Э3: имена и числа", () => {
  it("запасной — только имя rezerv-…; срок тишины дома больше срока опроса и меньше срока online", () => {
    expect(isReserveWorkerId("rezerv-cpu1")).toBe(true);
    expect(isReserveWorkerId("papi-stend")).toBe(false);
    expect(isReserveWorkerId("dev-algor")).toBe(false);
    expect(SILENT).toBeGreaterThanOrEqual(60);
    expect(SILENT).toBeLessThanOrEqual(300);
    expect(TRIAL_QUEUE_API_FROM_SEC).toBe(23 * H);
  });
});

type Lib = {
  keys: typeof import("@/lib/partner-api/keys");
  limit: typeof import("@/lib/partner-api/limit");
  repo: typeof import("@/lib/trial/repo-worker");
  plans: typeof import("@/app/api/partner/v1/plans/route");
  upload: typeof import("@/app/api/trial/route");
  claim: typeof import("@/app/api/trial/worker/claim/route");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let ip = 0;
let hip = 0;
const TOKEN = "w".repeat(40);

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
    method: "POST", body: fd, headers: { authorization: `Bearer ${key}`, "x-forwarded-for": `10.3.${Math.floor(ip / 200)}.${ip % 200}` },
  }));
  expect(r.status).toBe(201);
  const { id } = (await r.json()) as { id: string };
  await age(id, ageSec);
  return id;
}

async function humanJob(ageSec: number): Promise<string> {
  const fd = new FormData();
  fd.append("consent", "yes");
  fd.append("file", new Blob([new Uint8Array(png(6100 + ++hip))]), "plan.png");
  const up = await L.upload.POST(new Request("http://app/api/trial", { method: "POST", body: fd, headers: { "x-forwarded-for": `10.8.8.${20 + hip}` } }));
  expect(up.status).toBe(201);
  const id = ((await up.json()) as { id: string }).id;
  await age(id, ageSec);
  return id;
}

const age = (id: string, sec: number) => pg`update trial_jobs set created_at = now() - make_interval(secs => ${sec}), next_run_at = now() - interval '1 second' where id = ${id}`;
/** Воркер опрашивал сервер `sec` секунд назад. */
const seen = (id: string, sec: number) => pg`insert into trial_workers (id, last_seen) values (${id}, now() - make_interval(secs => ${sec}))
  on conflict (id) do update set last_seen = excluded.last_seen`;
const ledger = async (id: string) => (await pg`select kind from partner_limit_ledger where job_id = ${id} order by id`).map((r) => r.kind as string);
const status = async (id: string) => (await pg`select status, attempt, lease_token from trial_jobs where id = ${id}`)[0]!;
const reserve = () => L.repo.claim("rezerv-cpu1", "reserve");

describe.skipIf(!URL)("Z195-Э3: запасной исполнитель (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    process.env.PARTNER_API = "1";
    process.env.TRIAL_WORKER_TOKEN = TOKEN;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      keys: await import("@/lib/partner-api/keys"), limit: await import("@/lib/partner-api/limit"), repo: await import("@/lib/trial/repo-worker"),
      plans: await import("@/app/api/partner/v1/plans/route"), upload: await import("@/app/api/trial/route"), claim: await import("@/app/api/trial/worker/claim/route"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  beforeEach(async () => {
    process.env.PARTNER_API = "1";
    await pg`delete from partner_webhook_outbox`;
    await pg`delete from partner_limit_ledger`;
    await pg`delete from trial_jobs`;
    await pg`delete from trial_workers`;
    await pg`delete from partner_keys where 'api' = any(scopes)`;
    await pg`delete from partners`;
    await pg`delete from rate_limits where key like 'partner-api%'`;
    await pg`delete from rate_limits where key like 'trial:ip%:10.8.8.%'`;
    await fs.rm(DIR, { recursive: true, force: true });
    await fs.mkdir(DIR, { recursive: true });
  });

  afterAll(async () => {
    await pg?.end();
    await dbLock?.release();
    await fs.rm(DIR, { recursive: true, force: true });
    delete process.env.DATABASE_URL;
    delete process.env.PARTNER_API;
    delete process.env.TRIAL_WORKER_TOKEN;
  });

  it("дом жив (опрашивал недавно) — запасной ничего не получает, дом берёт сам", async () => {
    const k = await partner("p1", "online");
    const j = await partnerJob(k, "a", 600);
    await seen("papi-home", 10);
    expect(await reserve()).toBeNull();
    expect((await L.repo.claim("papi-home", "partner"))?.id).toBe(j);
  });

  it("дом отключён (молчит дольше срока) — запасной берёт задание партнёра и человека", async () => {
    const k = await partner("p1", "online");
    const jp = await partnerJob(k, "a", 600);
    const jh = await humanJob(600);
    await seen("papi-home", SILENT + 30);
    await seen("dev-home", SILENT + 30);
    const first = await reserve();
    const second = await reserve();
    expect([first?.id, second?.id].sort()).toEqual([jp, jh].sort());
    expect(first?.attempt).toBe(1);
    expect((await status(jp)).status).toBe("running");
  });

  it("совсем нет домашних воркеров — дом тоже «молчит»; свои опросы запасного дом не заменяют", async () => {
    const j = await humanJob(600);
    await seen("rezerv-cpu1", 1);
    expect((await reserve())?.id).toBe(j);
  });

  it("задание ждёт меньше срока дома (2 мин) — запасной его не трогает, дом ещё может успеть", async () => {
    const k = await partner("p1", "online");
    await partnerJob(k, "a", 60);
    await humanJob(60);
    await seen("papi-home", SILENT + 30);
    expect(await reserve()).toBeNull();
  });

  it("queue: до 23 часов запасной не берёт (платного нет), с 23-го — берёт", async () => {
    const k = await partner("q1", "queue");
    const j = await partnerJob(k, "q", 5 * H);
    await seen("papi-home", SILENT + 30);
    expect(await reserve()).toBeNull();
    await age(j, 23 * H + 5);
    expect((await reserve())?.id).toBe(j);
  });

  it("дом молчит в опросе, но ведёт долгое задание (живая аренда) — не «отключён»: запасной ждёт", async () => {
    const j1 = await humanJob(900);
    await humanJob(600);
    expect((await L.repo.claim("dev-home"))?.id).toBe(j1);          // дом взял первое и держит аренду
    await seen("dev-home", SILENT + 120);                             // опрос не шлёт (пул 1), но аренда жива
    expect(await reserve()).toBeNull();
  });

  it("API партнёров выключен — запасной всё равно подбирает задания людей при молчащем доме", async () => {
    process.env.PARTNER_API = "0";
    const j = await humanJob(600);
    await seen("dev-home", SILENT + 30);
    expect((await reserve())?.id).toBe(j);
  });

  it("ответ потерян: тот же результат пришёл дважды — один принятый итог, расчёт один", async () => {
    const k = await partner("p1", "online");
    const j = await partnerJob(k, "a", 600);
    await seen("papi-home", SILENT + 30);
    const c = (await reserve())!;
    const f = { id: c.id, attempt: c.attempt, leaseToken: c.leaseToken };
    const body = JSON.stringify({ v: 1, rooms: [] });
    expect(await L.repo.acceptResult(f, body, "h".repeat(64))).toBe("ok");
    const once = await ledger(j);
    expect(await L.repo.acceptResult(f, body, "h".repeat(64))).toBe("again");
    expect(await ledger(j)).toEqual(once);
    expect((await status(j)).status).toBe("done");
  });

  it("аренда потеряна: дом перехватил задание — запасной со старым токеном не бьёт сердце и не сдаёт итог, итог один", async () => {
    const k = await partner("p1", "online");
    const j = await partnerJob(k, "a", 600);
    await seen("papi-home", SILENT + 30);
    const old = (await reserve())!;
    await pg`update trial_jobs set lease_until = now() - interval '5 seconds' where id = ${j}`;      // запасной замолчал, аренда истекла
    await seen("papi-home", 1);                                                                      // дом ожил и забрал
    const mine = (await L.repo.claim("papi-home", "partner"))!;
    expect(mine.id).toBe(j);
    expect(mine.attempt).toBe(old.attempt + 1);
    expect(await L.repo.heartbeat({ id: j, attempt: old.attempt, leaseToken: old.leaseToken, stage: "raster" })).toBeNull();
    const body = JSON.stringify({ v: 1, rooms: [] });
    expect(await L.repo.acceptResult({ id: j, attempt: old.attempt, leaseToken: old.leaseToken }, body, "a".repeat(64))).toBe("lease_lost");
    expect((await status(j)).status).toBe("running");
    expect(await L.repo.acceptResult({ id: j, attempt: mine.attempt, leaseToken: mine.leaseToken }, body, "b".repeat(64))).toBe("ok");
    expect((await ledger(j)).filter((x) => x === "charge" || x === "refund")).toHaveLength(1);
  });

  const post = (b: unknown) => L.claim.POST(new Request("http://app/api/trial/worker/claim", {
    method: "POST", body: JSON.stringify(b), headers: { "content-type": "application/json", authorization: `Bearer ${TOKEN}` },
  }));

  it("ручка claim: lane=reserve ⇔ имя rezerv-…; пересборок запасному не отдаётся; опрос запасного в «живые воркеры /try» не попадает", async () => {
    expect((await post({ workerId: "rezerv-cpu1" })).status).toBe(400);                                    // имя запасного без очереди
    expect((await post({ workerId: "dev-x", lane: "reserve" })).status).toBe(400);                         // очередь запасного под чужим именем
    const j = await humanJob(600);
    await seen("dev-home", SILENT + 30);
    const r = await post({ workerId: "rezerv-cpu1", lane: "reserve", rebuilds: true, edit: true });
    expect(r.status).toBe(200);
    const b = (await r.json()) as { job: { id: string } | null; rebuild?: unknown };
    expect(b.job?.id).toBe(j);
    expect(b.rebuild).toBeUndefined();
    expect((await pg`select count(*)::int as n from trial_workers where id = 'rezerv-cpu1'`)[0]!.n).toBe(1);
    const { db } = await import("@/lib/db");
    const { sql } = await import("drizzle-orm");
    const { tryWorkersOnly } = await import("@/lib/partner-api/lane");
    for (const on of ["1", "0"]) {                                                                          // запасной не «живой воркер для людей» ни при включённом, ни при выключенном API
      process.env.PARTNER_API = on;
      const rows = (await db().execute(sql`select count(*)::int as n from trial_workers w where w.last_seen > now() - interval '30 seconds'${tryWorkersOnly(sql.raw("w"))}`)) as unknown as { n: number }[];
      expect(rows[0]!.n).toBe(0);
    }
  });
});
