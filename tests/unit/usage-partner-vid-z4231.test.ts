import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { haveJobCols } from "./_usage-cols";

// Z4231 (дыра, найдена приёмкой Z3837): `GET /api/usage/partner` передавал в отчёт старое `role` — у агента там «accountant», поэтому агент видел остаток пакета,
// список сотрудников компании и задания всех. Здесь — через саму ручку, с настоящими сессиями и настоящими ролями в базе (а не подставленной ролью, как в `usage-partner-db.test.ts`):
// что получает каждая роль. Настоящая Postgres (TEST_DATABASE_URL); нового типа роли в базе пока быть не может (check partner_staff_role_check) — его закрывает `lk-role-compatibility.test.ts`.

const URL_DB = process.env.TEST_DATABASE_URL;
const P = "usvz-";
const A = P + "a", B = P + "b";
const OWN = "o".repeat(40);
const NOW = new Date();

let pg: postgresT.Sql;
let dbLock: TrialDbLock | undefined;
let emit: typeof import("@/lib/usage/emit");
let route: typeof import("@/app/api/usage/partner/route");
let lk: typeof import("@/lib/lk/session");
const id = { admin: 0, acc: 0, agent: 0, agent2: 0, other: 0 };
let n = 0;
let HAVE = false;

describe.skipIf(!URL_DB)("Z4231: что получает каждая роль в отчёте использования компании (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL_DB!);
    process.env.DATABASE_URL = URL_DB;
    process.env.TRIAL_OWN_KEY = OWN;
    process.env.USAGE_TZ = "Europe/London";
    delete (globalThis as { __remlabUsage?: unknown }).__remlabUsage;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL_DB!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    HAVE = await haveJobCols(pg);
    emit = await import("@/lib/usage/emit"); route = await import("@/app/api/usage/partner/route"); lk = await import("@/lib/lk/session");
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from usage_events where job_id like ${P + "%"} or partner_id like ${P + "%"}`;
    await pg`delete from usage_daily where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from trial_jobs where id like ${P + "%"}`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  const ix = (name: string, fn: () => Promise<void>) => it(name, async (c) => { if (!HAVE) return c.skip(); await fn(); });
  const staff = async (partner: string, email: string, role: string) => Number((await pg`insert into partner_staff (partner_id, email, role) values (${partner}, ${email}, ${role}) returning id`)[0]!.id);
  const job = async (jid: string, partner: string, st: number) => {
    await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, created_by_staff_id, source_channel, result_expires_at, finished_at)
      values (${jid}, 'done', 'image/jpeg', 1, ${partner}, ${st}, 'lk', now() + interval '10 days', now())`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${partner}, 'reserve', -1, ${jid})`;
  };
  const get = async (staffId: number, qs = ""): Promise<{ status: number; text: string; j: Record<string, any> }> => {   // eslint-disable-line @typescript-eslint/no-explicit-any
    const res = await route.GET(new Request(`https://x.test/api/usage/partner${qs}`, { headers: { "x-forwarded-for": `10.8.${++n % 250}.${(n >> 8) % 250}`, cookie: `${lk.LK_COOKIE}=${lk.signLkToken(staffId, Date.now())!}` } }));
    const text = await res.text();
    return { status: res.status, text, j: text.startsWith("{") ? JSON.parse(text) : {} };
  };

  beforeEach(async () => {
    if (!HAVE) return;
    await clean();
    for (const p of [A, B]) await pg`insert into partners (id, name, mode) values (${p}, ${p}, 'live')`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${A}, 'paid', 10)`;
    id.admin = await staff(A, "adm@a.example", "admin"); id.acc = await staff(A, "buh@a.example", "accountant");
    id.agent = await staff(A, "agent.one@a.example", "agent"); id.agent2 = await staff(A, "agent.two@a.example", "agent"); id.other = await staff(B, "other@b.example", "admin");
    await job(P + "j1", A, id.admin); await job(P + "j2", A, id.agent); await job(P + "j3", A, id.agent2); await job(P + "jb", B, id.other);
    await emit.usageEvent("tour.published", { jobId: P + "j2", detail: { by: "ready" }, at: NOW });
    await emit.usageEvent("buyer.open", { jobId: P + "j2", sid: "sid-one-1234", channel: "buyer", at: NOW });
    await emit.usageEvent("buyer.open", { jobId: P + "j3", sid: "sid-two-1234", channel: "buyer", at: NOW });
  });

  ix("агент (настоящая роль в базе): только свои задания, остатка пакета нет, списка сотрудников нет, чужие визиты не считаются", async () => {
    const { status, text, j } = await get(id.agent);
    expect(status).toBe(200);
    expect(j.role).toBe("agent");
    expect(j.jobs.map((x: { id: string }) => x.id)).toEqual([P + "j2"]);
    expect(j.summary).toMatchObject({ created: 1, visits: 1 });
    expect(j.money.remaining).toBeNull();
    expect(j.agentOptions).toEqual([]);
    expect(text).not.toContain("adm@a.example");
    expect(text).not.toContain("agent.two");
    expect(text).not.toContain(P + "j1");
    expect(text).not.toContain(P + "j3");
  });

  ix("агент не расширяет отчёт параметрами: ни `agent=` чужого сотрудника, ни `partner=`, ни `role=`", async () => {
    const { j } = await get(id.agent, `?agent=${id.agent2}&partner=${B}&role=admin&staffId=${id.admin}`);
    expect(j.role).toBe("agent");
    expect(j.agentFilter).toBe(id.agent);
    expect(j.jobs.map((x: { id: string }) => x.id)).toEqual([P + "j2"]);
    expect(j.money.remaining).toBeNull();
  });

  ix("выгрузка агента: только его задания, без чужих", async () => {
    const { text } = await get(id.agent, "?format=csv");
    expect(text).toContain(P + "j2");
    for (const other of [P + "j1", P + "j3", P + "jb"]) expect(text, other).not.toContain(other);
  });

  ix("бухгалтер — как раньше: вся компания, остаток пакета, итоги по сотрудникам, списка заданий нет", async () => {
    const { j } = await get(id.acc);
    expect(j.role).toBe("accountant");
    expect(j.jobs).toBeNull();
    expect(j.money).toMatchObject({ remaining: 7, available: true });
    expect(j.summary.created).toBe(3);
    expect(j.agents.map((a: { label: string }) => a.label).sort()).toEqual(["adm", "agent.one", "agent.two"]);
    expect(j.agentOptions.length).toBe(4);
  });

  ix("администратор компании — как раньше: вся компания, остаток, список заданий; чужая компания не видна", async () => {
    const { text, j } = await get(id.admin);
    expect(j.role).toBe("admin");
    expect(j.money).toMatchObject({ remaining: 7, available: true });
    expect(j.jobs.map((x: { id: string }) => x.id).sort()).toEqual([P + "j1", P + "j2", P + "j3"]);
    expect(j.agentOptions.length).toBe(4);
    expect(text).not.toContain(P + "jb");
  });
});
