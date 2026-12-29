import { describe, expect, it, beforeAll, afterAll } from "vitest";
import { promises as fs } from "node:fs";
import path from "node:path";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Настоящие ручки «Каталог → Магазины» (Z177-n59a) с настоящей cookie владельца и Postgres (список отозванных входов): не вошёл — 404 везде,
// вошёл — 200 по снимку из tests/fixtures/magaziny. Гоняется только при TEST_DATABASE_URL (CI — job с сервисом postgres), иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const KEY = "o".repeat(40);

describe.skipIf(!URL)("админка: магазины и товары (real postgres)", () => {
  let dbLock: TrialDbLock | undefined;
  let session: typeof import("@/lib/admin/session");
  let list: typeof import("@/app/api/admin/magaziny/route");
  let tovary: typeof import("@/app/api/admin/magaziny/[mid]/tovary/route");
  let fidy: typeof import("@/app/api/admin/magaziny/[mid]/fidy/route");
  let karta: typeof import("@/app/api/admin/magaziny/[mid]/tovary/[id]/route");
  let csv: typeof import("@/app/api/admin/magaziny/[mid]/tovary.csv/route");
  const prev = { dir: process.env.CATALOG_SNAPSHOT_DIR, key: process.env.TRIAL_OWN_KEY, db: process.env.DATABASE_URL };

  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    // вход «Админ» сверяется со списком отозванных входов — нужна только эта таблица
    const pg = (await import("postgres")).default(URL!, { max: 1, onnotice: () => undefined });
    try {
      await pg.unsafe(await fs.readFile(path.join(process.cwd(), "db/init/082-admin-revoked-sessions.sql"), "utf8"));
    } finally {
      await pg.end();
    }
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = KEY;
    process.env.CATALOG_SNAPSHOT_DIR = path.join(process.cwd(), "tests/fixtures/magaziny");
    session = await import("@/lib/admin/session");
    list = await import("@/app/api/admin/magaziny/route");
    tovary = await import("@/app/api/admin/magaziny/[mid]/tovary/route");
    fidy = await import("@/app/api/admin/magaziny/[mid]/fidy/route");
    karta = await import("@/app/api/admin/magaziny/[mid]/tovary/[id]/route");
    csv = await import("@/app/api/admin/magaziny/[mid]/tovary.csv/route");
  }, TRIAL_DB_LOCK_WAIT_MS);
  afterAll(async () => {
    for (const [k, v] of [["CATALOG_SNAPSHOT_DIR", prev.dir], ["TRIAL_OWN_KEY", prev.key], ["DATABASE_URL", prev.db]] as const) {
      if (v === undefined) delete process.env[k];
      else process.env[k] = v;
    }
    await dbLock?.release();
  });

  const owner = () => `${session.ADMIN_COOKIE}=${session.signAdminToken(Date.now())!}`;
  const req = (p: string, cookie?: string) => new Request(`https://x.test${p}`, { headers: cookie ? { cookie } : {} });
  const mid = (m = "900001") => ({ params: Promise.resolve({ mid: m }) });

  it("без входа и с чужой cookie — 404 на каждой ручке; вошёл — 200", async () => {
    const forged = "lk_admin=1800000000000." + "0".repeat(64);
    const asks = (cookie?: string) => [
      list.GET(req("/api/admin/magaziny", cookie)),
      tovary.GET(req("/api/admin/magaziny/900001/tovary", cookie), mid()),
      fidy.GET(req("/api/admin/magaziny/900001/fidy", cookie), mid()),
      karta.GET(req("/api/admin/magaziny/900001/tovary/900001_80412311", cookie), { params: Promise.resolve({ mid: "900001", id: "900001_80412311" }) }),
      csv.GET(req("/api/admin/magaziny/900001/tovary.csv", cookie), mid()),
    ];
    for (const c of [undefined, forged]) for (const r of await Promise.all(asks(c))) expect(r.status).toBe(404);
    for (const r of await Promise.all(asks(owner()))) expect(r.status).toBe(200);
  });

  it("список через настоящую ручку: фильтр и страница доходят до чтения снимка", async () => {
    const r = await tovary.GET(req("/api/admin/magaziny/900001/tovary?sostoyanie=ne_goden&page=1", owner()), mid());
    const b = (await r.json()) as { naideno: number; per_page: number; items: { id: string }[] };
    expect(b.naideno).toBe(3);
    expect(b.per_page).toBe(50);
  });
});
