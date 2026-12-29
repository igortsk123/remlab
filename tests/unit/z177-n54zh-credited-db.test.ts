import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z177-n54ж (находка d1 «73 из 70»): знаменатель «осталось N из M» — всё начисленное (тест + оплата + компенсация + ручное «+»),
// а не только пакеты; «Куплено» — только оплаченное по счетам. Остаток больше «из» быть не может.

const URL = process.env.TEST_DATABASE_URL;
const P = "cr54-";

type Lib = { partners: typeof import("@/lib/admin/partners"); nach: typeof import("@/lib/admin/nachisleniya") };
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;

async function make(): Promise<string> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email) values (${id}, ${"Начислено " + n}, 'live', ${`${id}@cr54-test.example`})`;
  return id;
}
const add = (id: string, kind: string, qty: number, price: number | null) =>
  pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub, note) values (${id}, ${kind}, ${qty}, ${price}, ${kind === "adjust" ? "ручная правка" : null})`;

describe.skipIf(!URL)("Z177-n54ж: «осталось N из M» — M = начислено всего (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 4, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = { partners: await import("@/lib/admin/partners"), nach: await import("@/lib/admin/nachisleniya") };
  }, TRIAL_DB_LOCK_WAIT_MS);

  afterAll(async () => {
    await pg?.end({ timeout: 2 });
    await dbLock?.release();
  });

  it("тест 20 + оплата 50 + ручное +3: остаток 73 из 73 (не «73 из 70»), «Куплено» 50", async () => {
    const id = await make();
    await add(id, "test", 20, null);
    await add(id, "paid", 50, 149);
    await add(id, "adjust", 3, null);
    const p = (await L.partners.listPartners()).find((x) => x.id === id)!;
    expect(p.remaining).toBe(73);
    expect(p.credited).toBe(73);
    expect(p.remaining).toBeLessThanOrEqual(p.credited);
    const s = (await L.nach.summaryOf(id))!;
    expect(s).toMatchObject({ remaining: 73, credited: 73, paidQty: 50, bought: 70 });
    expect(s.boughtRub).toBe(7450);
  });

  it("ручное списание «−» знаменатель не уменьшает: 20 + (−5) → осталось 15 из 20", async () => {
    const id = await make();
    await add(id, "test", 20, null);
    await add(id, "adjust", -5, null);
    const p = (await L.partners.listPartners()).find((x) => x.id === id)!;
    expect([p.remaining, p.credited]).toEqual([15, 20]);
  });
});
