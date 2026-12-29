import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { png } from "./_trial-helpers";

// Z195-Э2, приёмка c2 (❓4): процесс `claude` внутри opus_agent живёт в ОЧИЩЕННОМ окружении — имена с TOKEN/KEY/SECRET туда не попадают (opus_agent.clean_env), поэтому токен воркера
// ему не дать и не надо. Ручка учёта вызовов принимает обращение и по токену АРЕНДЫ задания (он не секрет воркера: только это задание, и только учёт вызовов):
//   open — аренда проверяется самим openCall; event/close — токен аренды должен совпасть с тем, под которым вызов открыт. Ни токена воркера, ни токена аренды — 401.
// Гоняется только при TEST_DATABASE_URL.
const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `call-route-${process.pid}`);
const TOKEN = "w".repeat(40);

type Lib = {
  repo: typeof import("@/lib/trial/repo-worker");
  create: typeof import("@/lib/trial/repo-create");
  route: typeof import("@/app/api/trial/worker/call/route");
  token: typeof import("@/lib/token");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;

async function leased() {
  const id = L.token.randomToken();
  const partPath = path.join(DIR, `${id}.part`);
  await fs.writeFile(partPath, png(100));
  await L.create.commitUpload({ partPath, mime: "image/png", bytes: 100, inputHash: "h".repeat(64), listing: "x" }, id, DIR);
  const c = await L.repo.claim("w1");
  return { id, attempt: c!.attempt, leaseToken: c!.leaseToken };
}
const post = (body: unknown, bearer: string | null) =>
  L.route.POST(new Request("http://app/api/trial/worker/call", {
    method: "POST", body: JSON.stringify(body), headers: { "content-type": "application/json", ...(bearer ? { authorization: `Bearer ${bearer}` } : {}) },
  }));
const open = (j: { id: string; attempt: number; leaseToken: string }, cid: string, over: Record<string, unknown> = {}) =>
  ({ op: "open", id: cid, jobId: j.id, workerId: "w1", key: "k", phase: "", path: "api", reason: "", transition: true, attempt: j.attempt, leaseToken: j.leaseToken, ...over });

describe.skipIf(!URL)("Z195-Э2: ручка учёта вызовов принимает токен аренды (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    process.env.TRIAL_WORKER_TOKEN = TOKEN;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      repo: await import("@/lib/trial/repo-worker"), create: await import("@/lib/trial/repo-create"),
      route: await import("@/app/api/trial/worker/call/route"), token: await import("@/lib/token"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  beforeEach(async () => {
    await pg`delete from trial_jobs`;
    await pg`delete from trial_workers`;
    await pg`delete from rate_limits where key like 'trial%'`;
    await fs.rm(DIR, { recursive: true, force: true });
    await fs.mkdir(DIR, { recursive: true });
  });

  afterAll(async () => {
    await pg?.end();
    await dbLock?.release();
    await fs.rm(DIR, { recursive: true, force: true });
    delete process.env.DATABASE_URL;
  });

  it("с токеном воркера — как прежде (open → event → close)", async () => {
    const j = await leased();
    expect((await post(open(j, "cc-w1"), TOKEN)).status).toBe(200);
    expect((await post({ op: "event", id: "cc-w1", kind: "request_sent" }, TOKEN)).status).toBe(200);
    expect(await (await post({ op: "close", id: "cc-w1", ok: true, usd: 0.1 }, TOKEN)).json()).toMatchObject({ ok: true, state: "settled" });
  });

  it("без токена воркера, по токену аренды: open, event, close проходят — так зовёт агент в очищенном окружении", async () => {
    const j = await leased();
    expect(await (await post(open(j, "cc-l1"), null)).json()).toMatchObject({ ok: true, again: false });
    expect((await post({ op: "event", id: "cc-l1", kind: "request_sent", leaseToken: j.leaseToken }, null)).status).toBe(200);
    expect(await (await post({ op: "close", id: "cc-l1", ok: false, errorCode: "api_server", requestSent: true, leaseToken: j.leaseToken }, null)).json()).toMatchObject({ ok: true, state: "failed" });
  });

  it("ни токена воркера, ни верного токена аренды — отказ, вызов не открыт и не закрыт чужим", async () => {
    const j = await leased();
    const other = await post(open(j, "cc-x1", { leaseToken: "z".repeat(24) }), null);
    expect([401, 409]).toContain(other.status);                                          // чужая аренда: учёт не пускает
    expect((await pg`select count(*)::int as n from read_calls`)[0]!.n).toBe(0);
    await post(open(j, "cc-x2"), null);
    expect((await post({ op: "event", id: "cc-x2", kind: "request_sent" }, null)).status).toBe(401);                                   // нет ни токена воркера, ни токена аренды
    expect((await post({ op: "close", id: "cc-x2", ok: true, leaseToken: "z".repeat(24) }, null)).status).toBe(401);                   // чужой токен аренды
    expect((await pg`select state from read_calls where id = 'cc-x2'`)[0]!.state).toBe("chosen");                                    // остался как был
    expect((await post({ op: "close", id: "cc-x2", ok: true }, "bad-token-xxxxxxxx")).status).toBe(401);
  });
});
