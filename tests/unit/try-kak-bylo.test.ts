import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { png } from "./_trial-helpers";

// «/try как было» (план partner-api-01 v5 § «Старый /try не трогаем», владелец TG 4910: «старый /try не ломать»).
// Путь человека на НАСТОЯЩЕЙ Postgres: загрузка → допуск → claim → итог / повтор / отказ / истёкшая аренда → уборка → публичные ручки и тур.
// Итог сверяется с образцом `fixtures/try-kak-bylo.json`, снятым этим же файлом на origin/main `17ead1dc5` (до API партнёров):
//   KAK_BYLO_ZAPISAT=1 TEST_DATABASE_URL=… npx vitest run tests/unit/try-kak-bylo.test.ts   (в копии на 17ead1dc5)
// Сверка — при выключенном API (по умолчанию) и при включённом: задания людей идут одинаково, пока заданий партнёров нет.
// Файл не знает про API партнёров — поэтому идёт и на старом коде. Что выключатель действительно выключает — `partner-api-db.test.ts`.
// Гоняется только при TEST_DATABASE_URL (CI — job с сервисом postgres), иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `try-kak-bylo-${process.pid}`);
const FIXTURE = path.join(process.cwd(), "tests/unit/fixtures/try-kak-bylo.json");
const ENV_KEYS = ["PARTNER_API", "TRIAL_QUEUE_MAX", "TRIAL_DAILY_CAP"] as const;

type Lib = {
  repo: typeof import("@/lib/trial/repo-worker");
  create: typeof import("@/lib/trial/repo-create");
  retention: typeof import("@/lib/trial/retention");
  db: typeof import("@/lib/db");
  upload: typeof import("@/app/api/trial/route");
  trialView: typeof import("@/app/api/trial/[id]/route");
  trialResult: typeof import("@/app/api/trial/[id]/result/route");
  tour: typeof import("@/app/try/[id]/tour/[[...path]]/route");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let run = 0;
const saved: Record<string, string | undefined> = {};

/** Один проход пути человека; номера заданий — метками A…E, время — не сравнивается. */
async function scenario(): Promise<Record<string, unknown>> {
  run += 1;
  const out: Record<string, unknown> = {};
  const labels = new Map<string, string>();
  const upload = async (label: string, size: number, extra: { consent?: string; listing?: string } = {}) => {
    const fd = new FormData();
    fd.append("listing", extra.listing ?? "2-комн. квартира 54 м², кухня 9 м²");
    fd.append("consent", extra.consent ?? "yes");
    fd.append("file", new Blob([new Uint8Array(png(size))]), "plan.png");
    const r = await L.upload.POST(new Request("http://app/api/trial", { method: "POST", body: fd,
      headers: { "x-forwarded-for": `10.77.${run}.${labels.size + 10}` } }));
    const b = (await r.json()) as Record<string, unknown>;
    if (typeof b.id === "string") labels.set(b.id, label);
    return { status: r.status, keys: Object.keys(b).sort(), error: b.error ?? null };
  };
  const label = (id: string | undefined) => (id ? labels.get(id) ?? "?" : null);
  const idOf = (l: string) => [...labels].find(([, v]) => v === l)![0];

  process.env.TRIAL_QUEUE_MAX = "4";
  out.upload = {
    A: await upload("A", 2048), B: await upload("B", 3000), C: await upload("C", 4000), D: await upload("D", 5000),
    full: await upload("E", 6000),                                                  // очередь 4 полна → отказ
  };
  out.precheck = { full: await L.create.admissionPrecheck(process.env) };

  const c1 = await L.repo.claim("w-kak-bylo");
  out.claimKeys = c1 ? Object.keys(c1).sort() : null;
  if (c1 && "partner" in c1) out.claimPartner = c1.partner;                     // поле только при включённом API (шаг 3); на origin/main его нет
  out.claimA = c1 ? { id: label(c1.id), attempt: c1.attempt, kind: c1.kind, byMachine: c1.byMachine, komnaty: c1.komnaty } : null;
  const fA = { id: c1!.id, attempt: c1!.attempt, leaseToken: c1!.leaseToken };
  out.acceptA = [await L.repo.acceptResult(fA, JSON.stringify({ version: 1 }), "a".repeat(64)),
    await L.repo.acceptResult(fA, JSON.stringify({ version: 1 }), "a".repeat(64))];

  const c2 = await L.repo.claim("w-kak-bylo");
  out.failB = { id: label(c2?.id), r: await L.repo.failJob({ id: c2!.id, attempt: c2!.attempt, leaseToken: c2!.leaseToken,
    code: "pipeline_error", retryable: true, retryAfterSec: 600 }) };
  const c3 = await L.repo.claim("w-kak-bylo");
  out.failC = { id: label(c3?.id), r: await L.repo.failJob({ id: c3!.id, attempt: c3!.attempt, leaseToken: c3!.leaseToken,
    code: "not_plan", retryable: false, detail: "plan=no" }) };
  const c4 = await L.repo.claim("w-kak-bylo");
  out.claimD = label(c4?.id);
  await pg`update trial_jobs set lease_until = now() - interval '1 minute', attempt = max_attempts where id = ${c4!.id}`;
  out.exhausted = await L.repo.exhaustExpired();
  out.precheck = { ...(out.precheck as object), after: await L.create.admissionPrecheck(process.env) };
  out.upload = { ...(out.upload as object), E2: await upload("E", 6000),             // место освободилось — тот же файл проходит
    noConsent: await upload("F", 7000, { consent: "no" }), noListing: await upload("G", 7100, { listing: " " }) };

  const later = new Date(Date.now() + 25 * 3_600_000);
  const ret = await L.db.db().transaction((tx) => L.retention.trialRetention(tx, later));
  out.retention = JSON.parse(JSON.stringify(ret, (_k, v) => (typeof v === "string" && labels.has(v) ? labels.get(v) : v)));

  const jobs = await pg`select id, status, error_code, attempt, result_version, (result is not null) as has_result,
    (edit_key_hash is not null) as has_key, by_machine, consent_version is not null as consent from trial_jobs order by created_at, id`;
  out.jobs = jobs.map((j) => ({ ...j, id: label(j.id as string) }));

  const ctx = (id: string) => ({ params: Promise.resolve({ id }) });
  const pub: Record<string, unknown> = {};
  for (const l of ["A", "B", "C", "D", "E"]) {
    const id = idOf(l);
    pub[l] = {
      view: (await L.trialView.GET(new Request("http://app/x"), ctx(id))).status,
      result: (await L.trialResult.GET(new Request("http://app/x"), ctx(id))).status,
    };
  }
  pub.bad = (await L.trialView.GET(new Request("http://app/x"), ctx("../../etc/passwd"))).status;
  pub.tourA = (await L.tour.GET(new Request(`http://app/try/${idOf("A")}/tour/`), { params: Promise.resolve({ id: idOf("A"), path: [] }) })).status;
  out.public = pub;
  return out;
}

describe.skipIf(!URL)("/try как было (real postgres, образец origin/main 17ead1dc5)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    for (const k of ENV_KEYS) saved[k] = process.env[k];
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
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
      repo: await import("@/lib/trial/repo-worker"),
      create: await import("@/lib/trial/repo-create"),
      retention: await import("@/lib/trial/retention"),
      db: await import("@/lib/db"),
      upload: await import("@/app/api/trial/route"),
      trialView: await import("@/app/api/trial/[id]/route"),
      trialResult: await import("@/app/api/trial/[id]/result/route"),
      tour: await import("@/app/try/[id]/tour/[[...path]]/route"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  beforeEach(async () => {
    await pg`delete from trial_jobs`;
    await pg`delete from rate_limits where key like 'trial:ip%:10.77.%'`;                    // счётчик загрузок с адресов сценария: образец снят на чистой базе
    await fs.rm(DIR, { recursive: true, force: true });
    await fs.mkdir(DIR, { recursive: true });
    for (const k of ENV_KEYS) delete process.env[k];
  });

  afterAll(async () => {
    await pg?.end();
    await dbLock?.release();
    await fs.rm(DIR, { recursive: true, force: true });
    for (const k of ENV_KEYS) if (saved[k] === undefined) delete process.env[k]; else process.env[k] = saved[k];
    delete process.env.DATABASE_URL;
  });

  it("API партнёров выключен (по умолчанию): путь человека — ровно как на origin/main", async () => {
    const got = await scenario();
    if (process.env.KAK_BYLO_ZAPISAT === "1") {
      await fs.writeFile(FIXTURE, JSON.stringify(got, null, 2) + "\n");
      return;
    }
    expect(got).toEqual(JSON.parse(await fs.readFile(FIXTURE, "utf8")));
  });

  it("API партнёров включён, заданий партнёров нет: путь человека тот же (воркеру — лишь поля partner: false и vyzov)", async () => {
    if (process.env.KAK_BYLO_ZAPISAT === "1") return;
    process.env.PARTNER_API = "1";
    const want = JSON.parse(await fs.readFile(FIXTURE, "utf8")) as Record<string, unknown>;
    const got = await scenario();
    // включённый API добавляет воркеру ровно два поля: `partner: false` у задания человека (воркер по нему не меняет путь человека)
    // и `vyzov` — режим и возраст для вызывальщика чтения (Z195-Э1; у человека — «human»)
    expect(got.claimPartner).toBe(false);
    expect(got.claimKeys).toEqual([...(want.claimKeys as string[]), "partner", "vyzov"].sort());
    delete got.claimPartner;
    got.claimKeys = want.claimKeys;
    expect(got).toEqual(want);
  });
});
