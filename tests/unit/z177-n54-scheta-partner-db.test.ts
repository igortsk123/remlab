import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z177-n54в: `GET /api/admin/scheta?partner=<id>` — счета одного партнёра (вкладка «Счета» на странице партнёра, находка a1).
// Партнёр A не видит счета B (фильтр в SQL, и счётчики тоже); без `partner` — все, как раньше; неизвестный партнёр — пусто; не владелец — 404; слишком длинный id — 400.

vi.mock("@/lib/leads/tg", () => ({ ADMIN_TG_TOKEN: () => "t", ADMIN_TG_CHAT: () => "1", tgSend: async () => ({ message_id: 1 }) }));

const URL = process.env.TEST_DATABASE_URL;
const KEY = "o".repeat(40);
const P = "sch54-";
const BUYER = { name: "ИП Шубина Ю. А.", inn: "420221376189" };

type Lib = {
  list: typeof import("@/app/api/admin/scheta/route");
  issue: typeof import("@/app/api/admin/scheta/issue/route");
  session: typeof import("@/lib/admin/session");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;

const owner = () => `${L.session.ADMIN_COOKIE}=${L.session.signAdminToken(Date.now())!}`;
const get = (qs: string, cookie: string | null = owner()) => L.list.GET(new Request(`https://x.test/api/admin/scheta${qs}`, { headers: cookie ? { cookie } : {} }));
const issue = (partnerId: string, qty: number) =>
  L.issue.POST(new Request("https://x.test/api/admin/scheta/issue", {
    method: "POST", headers: { "content-type": "application/json", cookie: owner() }, body: JSON.stringify({ partnerId, qty, ...BUYER }),
  }));
async function make(): Promise<string> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email, contract_no, contract_date) values (${id}, ${"Счёт54 " + n}, 'live', ${`${id}@sch54-test.example`}, '12', '2026-12-25')`;
  await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${id}, 'paid', 10, 130)`;
  return id;
}
type Res = { items: { partnerId: string; nomer: string }[]; counts: { open: number; paid: number; all: number } };
const json = async (r: Response) => (await r.json()) as Res;

describe.skipIf(!URL)("Z177-n54в: «Счета» — фильтр по партнёру (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = KEY;
    process.env.PARTNER_API = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 4, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      list: await import("@/app/api/admin/scheta/route"),
      issue: await import("@/app/api/admin/scheta/issue/route"),
      session: await import("@/lib/admin/session"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_topup_requests where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from admin_audit_log where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
    await pg`delete from rate_limits where key like ${"admin-topup:" + P + "%"}`.catch(() => undefined);
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("партнёр A не видит счета B; без partner — оба; счётчики — по выбранному партнёру", async () => {
    const a = await make();
    const b = await make();
    expect((await issue(a, 100)).status).toBe(200);
    expect((await issue(b, 100)).status).toBe(200);
    // у B ещё один счёт: прежний открытый закроется («Заменён»), в «Все» у B будет 2, в «Ждут оплаты» — 1
    expect((await issue(b, 200)).status).toBe(200);

    const ra = await json(await get(`?filter=all&partner=${a}`));
    expect(ra.items.map((i) => i.partnerId)).toEqual([a]);
    expect(ra.counts).toEqual({ open: 1, paid: 0, all: 1 });

    const rb = await json(await get(`?filter=all&partner=${b}`));
    expect(rb.items.every((i) => i.partnerId === b)).toBe(true);
    expect(rb.items).toHaveLength(2);
    expect(rb.items.map((i) => i.nomer)).not.toContain(ra.items[0]!.nomer);
    expect(rb.counts.all).toBe(2);

    const open = await json(await get(`?partner=${b}`));   // по умолчанию — «ждут оплаты»
    expect(open.items).toHaveLength(1);

    const all = await json(await get("?filter=all"));
    expect(all.items.filter((i) => i.partnerId === a || i.partnerId === b)).toHaveLength(3);
  });

  it("неизвестный партнёр — пусто, а не чужие счета; пустой partner — как без него", async () => {
    const a = await make();
    expect((await issue(a, 100)).status).toBe(200);
    const none = await json(await get(`?filter=all&partner=${P}net-takogo`));
    expect(none.items).toEqual([]);
    expect(none.counts).toEqual({ open: 0, paid: 0, all: 0 });
    expect((await json(await get("?filter=all&partner="))).items.some((i) => i.partnerId === a)).toBe(true);
  });

  it("не владелец и без входа — 404 (с partner и без); слишком длинный partner — 400; SQL-подобное значение — просто пусто", async () => {
    const a = await make();
    expect((await get(`?partner=${a}`, null)).status).toBe(404);
    expect((await get(`?partner=${a}`, "lk_session=zzz")).status).toBe(404);
    expect((await get(`?partner=${"x".repeat(65)}`)).status).toBe(400);
    const inj = await get(`?filter=all&partner=${encodeURIComponent("' or 1=1 --")}`);
    expect(inj.status).toBe(200);
    expect((await json(inj)).items).toEqual([]);
  });
});
