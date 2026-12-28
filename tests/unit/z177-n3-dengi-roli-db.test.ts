import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Сборка 3e (ведущий №3, дефекты прохода a6 на 3c/3d), на НАСТОЯЩЕЙ Postgres:
//  C15 — деньги кабинета (остаток, история, подписка, отчёт, счета) агенту закрыты 403 `forbidden_perm`, администратору и бухгалтеру открыты; заявка на пополнение и подписка — только с `finance.invoice`;
//  G03 — в /try агент остаётся агентом (`agent-actor.ts` берёт `staffRole`, а не прежнее `role` = «accountant»);
//  C08 — у нового партнёра с телефоном сразу есть администратор в `partner_staff` (окно «Вход в кабинет» выдаёт код), без телефона — строки нет.
// Гоняется только при TEST_DATABASE_URL, иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const P = "zn3-";

type Lib = {
  limit: typeof import("@/app/api/lk/limit/route");
  limitReq: typeof import("@/app/api/lk/limit/request/route");
  istoriya: typeof import("@/app/api/lk/istoriya/route");
  podpiska: typeof import("@/app/api/lk/podpiska/route");
  otchet: typeof import("@/app/api/lk/otchet/route");
  lk: typeof import("@/lib/lk/session");
  actor: typeof import("@/lib/trial/agent-actor");
  pkg: typeof import("@/lib/admin/package");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;
const initDir = path.join(process.cwd(), "db/init");

const ip = () => `192.0.2.${1 + Math.floor(Math.random() * 250)}`;
const hdr = (cookie: string | null) => ({ "content-type": "application/json", "x-forwarded-for": ip(), ...(cookie ? { cookie } : {}) });
const tokenOf = (staffId: number) => `${L.lk.LK_COOKIE}=${L.lk.signLkToken(staffId, Date.now())!}`;
const get = (h: (req: Request) => Promise<Response>, url: string, cookie: string | null) => h(new Request(url, { headers: hdr(cookie) }));
const post = (h: (req: Request) => Promise<Response>, url: string, cookie: string | null, body: unknown = {}) =>
  h(new Request(url, { method: "POST", headers: hdr(cookie), body: JSON.stringify(body) }));

async function make(): Promise<{ id: string; admin: string; accountant: string; agent: string }> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode) values (${id}, ${"Партнёр " + id}, 'test')`;
  const mk = async (role: string, ph: string) => {
    const [s] = await pg`insert into partner_staff (partner_id, phone, role, name, can_try, can_api) values (${id}, ${ph + String(1000000 + ++n)}, ${role}, ${role}, ${role === "agent"}, ${role === "agent"}) returning id`;
    return tokenOf(Number(s!.id));
  };
  return { id, admin: await mk("admin", "7921"), accountant: await mk("accountant", "7922"), agent: await mk("agent", "7923") };
}

describe.skipIf(!URL)("деньги и роли кабинета, /try агента, админ нового партнёра — сборка 3e (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = "o".repeat(40);
    process.env.PARTNER_API = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const files = (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort();
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of files) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      limit: await import("@/app/api/lk/limit/route"),
      limitReq: await import("@/app/api/lk/limit/request/route"),
      istoriya: await import("@/app/api/lk/istoriya/route"),
      podpiska: await import("@/app/api/lk/podpiska/route"),
      otchet: await import("@/app/api/lk/otchet/route"),
      lk: await import("@/lib/lk/session"),
      actor: await import("@/lib/trial/agent-actor"),
      pkg: await import("@/lib/admin/package"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from admin_audit_log where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("C15: чтение денег — агенту 403 forbidden_perm, администратору и бухгалтеру 200 (остаток, история, подписка, отчёт)", async () => {
    const x = await make();
    const reads: Array<[string, (req: Request) => Promise<Response>]> = [
      ["https://x.test/api/lk/limit", L.limit.GET], ["https://x.test/api/lk/istoriya", L.istoriya.GET],
      ["https://x.test/api/lk/podpiska", L.podpiska.GET], ["https://x.test/api/lk/otchet", L.otchet.GET],
    ];
    for (const [url, h] of reads) {
      const a = await get(h, url, x.agent);
      expect([url, a.status, ((await a.json()) as { error?: string }).error]).toEqual([url, 403, "forbidden_perm"]);
      for (const who of [x.admin, x.accountant]) expect([url, (await get(h, url, who)).status]).toEqual([url, 200]);
      expect([url, (await get(h, url, null)).status]).toEqual([url, 401]);
    }
  });

  it("C15: остановленная компания — «Лимит», «История», «Подписка» читает администратор (200), агенту по-прежнему 403", async () => {
    const x = await make();
    await pg`update partners set stopped = true where id = ${x.id}`;
    for (const [url, h] of [["https://x.test/api/lk/limit", L.limit.GET], ["https://x.test/api/lk/istoriya", L.istoriya.GET], ["https://x.test/api/lk/podpiska", L.podpiska.GET]] as const) {
      expect([url, (await get(h, url, x.admin)).status]).toEqual([url, 200]);
      expect([url, (await get(h, url, x.agent)).status]).toEqual([url, 403]);
    }
  });

  it("C15: заявка на пополнение и подписка — агенту 403 forbidden_perm (нужно finance.invoice), остаток не меняется", async () => {
    const x = await make();
    const a = await post(L.limitReq.POST, "https://x.test/api/lk/limit/request", x.agent, { qty: 100 });
    expect([a.status, ((await a.json()) as { error?: string }).error]).toEqual([403, "forbidden_perm"]);
    const b = await post(L.podpiska.POST, "https://x.test/api/lk/podpiska", x.agent, { qty: 100, day: 5 });
    expect([b.status, ((await b.json()) as { error?: string }).error]).toEqual([403, "forbidden_perm"]);
    const c = await L.podpiska.PATCH(new Request("https://x.test/api/lk/podpiska", { method: "PATCH", headers: hdr(x.agent), body: JSON.stringify({ cancel: true }) }));
    expect(c.status).toBe(403);
    const [led] = await pg`select count(*)::int as n from partner_limit_ledger where partner_id = ${x.id}`;
    expect(led!.n).toBe(0);
  });

  it("G03: /try видит агента агентом, администратора — администратором, бухгалтера — бухгалтером", async () => {
    const x = await make();
    const of = async (cookie: string) => (await L.actor.agentActorOfRequest(new Request("https://x.test/api/trial/x", { headers: hdr(cookie) })))?.role;
    expect([await of(x.agent), await of(x.admin), await of(x.accountant)]).toEqual(["agent", "admin", "accountant"]);
  });

  it("C08: новый партнёр с телефоном — сразу администратор в partner_staff; без телефона — строки нет", async () => {
    const withPhone = await L.pkg.createPartner({ name: `${P}tel-${Date.now().toString(36)}`, email: "", phone: "+7 921 555-01-02", size: 5, vid: "test", lowMail: false } as never, "test-actor");
    expect(withPhone.ok).toBe(true);
    const id = (withPhone as { id: string }).id;
    const rows = await pg`select role, phone, active from partner_staff where partner_id = ${id}`;
    expect(rows.map((r) => [r.role, r.phone, r.active])).toEqual([["admin", "79215550102", true]]);
    const without = await L.pkg.createPartner({ name: `${P}bez-${Date.now().toString(36)}`, email: "", phone: "", size: 5, vid: "test", lowMail: false } as never, "test-actor");
    expect(without.ok).toBe(true);
    const none = await pg`select id from partner_staff where partner_id = ${(without as { id: string }).id}`;
    expect(none.length).toBe(0);
  });
});
