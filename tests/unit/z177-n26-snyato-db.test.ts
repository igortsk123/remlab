// Z177 (находка d1, n26, Б-1): «Админ → Все загрузки» и карточка загрузки показывают снятое партнёром задание как «Снято», а не «Готово»/«Истёк срок»
// (раньше статус брался из `trial_jobs.status` без `partner_revoked_at`: владелец видел снятое как действующее). Фильтр «Статус → Снято» и обычные статусы не пересекаются.
import { promises as fs, readFileSync } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

const URL_DB = process.env.TEST_DATABASE_URL;
const P = "lksn-";

type Lib = {
  list: typeof import("@/app/api/admin/uploads/route");
  card: typeof import("@/app/api/admin/uploads/[id]/route");
  session: typeof import("@/lib/admin/session");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;

const owner = () => `${L.session.ADMIN_COOKIE}=${L.session.signAdminToken(Date.now())!}`;
type Item = { id: string; status: string };
const items = async (qs = ""): Promise<Item[]> =>
  ((await (await L.list.GET(new Request(`https://x.test/api/admin/uploads?${qs}`, { headers: { cookie: owner() } }))).json()) as { items: Item[] }).items.filter((i) => i.id.startsWith(P));
const job = async (id: string, status: string, revoked: boolean) => {
  await pg`insert into trial_jobs (id, status, input_mime, input_bytes, created_at, result_expires_at, partner_revoked_at)
    values (${P + id}, ${status}, 'image/png', 10, now(), now() + interval '300 days', ${revoked ? new Date() : null})`;
};

describe.skipIf(!URL_DB)("админка: снятое партнёром задание — «Снято» (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL_DB!);
    process.env.DATABASE_URL = URL_DB;
    process.env.TRIAL_OWN_KEY = "o".repeat(40);
    process.env.PARTNER_API = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL_DB!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      list: await import("@/app/api/admin/uploads/route"),
      card: await import("@/app/api/admin/uploads/[id]/route"),
      session: await import("@/lib/admin/session"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);
  const clean = async () => {
    await pg`delete from trial_access_log where job_id like ${P + "%"}`;
    await pg`delete from trial_jobs where id like ${P + "%"}`;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("список: снятое готовое — «revoked»; живое готовое — «done»; снятое с любым статусом в базе — тоже «revoked»", async () => {
    await job("snyato1", "done", true);
    await job("snyato2", "expired", true);
    await job("zhivoe1", "done", false);
    await job("zhivoe2", "running", false);
    const by = Object.fromEntries((await items()).map((i) => [i.id.slice(P.length), i.status]));
    expect(by).toEqual({ snyato1: "revoked", snyato2: "revoked", zhivoe1: "done", zhivoe2: "running" });
  });

  it("фильтр «Статус»: «Снято» — только снятые; «Готово» — только живые готовые (снятое из «Готово» ушло)", async () => {
    await job("snyato1", "done", true);
    await job("zhivoe1", "done", false);
    expect((await items("status=revoked")).map((i) => i.id.slice(P.length))).toEqual(["snyato1"]);
    expect((await items("status=done")).map((i) => i.id.slice(P.length))).toEqual(["zhivoe1"]);
  });

  it("карточка загрузки на 375 не шире экрана: кнопка метки «тест» переносится (d1, n28-1)", () => {
    const card = readFileSync(path.join(process.cwd(), "components/lk/UploadCard.tsx"), "utf8");
    expect(card).toMatch(/className="ml-2 max-w-full whitespace-normal text-right"[\s\S]*?data-testid="card-test-mark"/);
  });
  it("карточка загрузки: статус «revoked»", async () => {
    await job("snyato1", "done", true);
    const r = await L.card.GET(new Request(`https://x.test/api/admin/uploads/${P}snyato1`, { headers: { cookie: owner() } }), { params: Promise.resolve({ id: `${P}snyato1` }) });
    expect(r.status).toBe(200);
    expect(((await r.json()) as { status: string }).status).toBe("revoked");
  });
});
