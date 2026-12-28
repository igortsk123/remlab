import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z179, часть 1: «Пополнить» без договора — отказ `no_contract`, номер счёта из очереди не берётся, заявки нет. На настоящей Postgres (TEST_DATABASE_URL).

vi.mock("@/lib/leads/tg", () => ({ ADMIN_TG_TOKEN: () => "t", ADMIN_TG_CHAT: () => "1", tgSend: async () => ({ message_id: 1 }) }));

const URL = process.env.TEST_DATABASE_URL;
const P = "dgvr-";
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let T: typeof import("@/lib/lk/limit");
let D: typeof import("@/lib/partner/dogovor");
let n = 0;
const BUYER = { name: "ИП Шубина Ю. А.", inn: "420221376189" };

async function make(contractNo: string | null, contractDate: string | null = null): Promise<string> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email, contract_no, contract_date) values (${id}, ${"Договор " + n}, 'live', ${`${id}@dgvr-test.example`}, ${contractNo}, ${contractDate})`;
  await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${id}, 'paid', 100, 130)`;
  await pg`insert into partner_staff (partner_id, email, role) values (${id}, ${`${id}@dgvr-test.example`}, 'admin')`;
  return id;
}
const staffOf = async (id: string) => Number((await pg`select id from partner_staff where partner_id = ${id} limit 1`)[0]!.id);
const seqLast = async () => Number((await pg`select last_value::int as last from partner_invoice_seq`)[0]!.last);
const topupRows = async (id: string) => Number((await pg`select count(*)::int as n from partner_topup_requests where partner_id = ${id}`)[0]!.n);

describe.skipIf(!URL)("Z179: правило «без договора» на базе", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    T = await import("@/lib/lk/limit");
    D = await import("@/lib/partner/dogovor");
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_topup_requests where partner_id like ${P + "%"}`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from admin_audit_log where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("«Пополнить»: номера нет (null, пусто, пробелы) — no_contract; счёт не собран, номер из очереди не взят, заявки нет", async () => {
    for (const no of [null, "", "   "]) {
      const id = await make(no);
      const last = await seqLast();
      expect(await T.requestTopup(id, await staffOf(id), 100, BUYER)).toEqual({ ok: false, error: "no_contract" });
      expect(await seqLast()).toBe(last);
      expect(await topupRows(id)).toBe(0);
      expect((await pg`select legal_name from partners where id = ${id}`)[0]!.legal_name).toBeNull();   // данные покупателя тоже не записаны
    }
  });

  it("«Пополнить»: договор есть (номер без даты — тоже) — счёт выписан, основание в нём из карточки", async () => {
    const id = await make("5/2026");
    const r = await T.requestTopup(id, await staffOf(id), 100, BUYER);
    expect(r).toMatchObject({ ok: true, qty: 100, unit: 130, sum: 13000 });
    expect(await topupRows(id)).toBe(1);
  });

  it("партнёра нет — not_found, а не no_contract", async () => {
    expect(await T.requestTopup(`${P}net-takogo`, 1, 100, BUYER)).toEqual({ ok: false, error: "not_found" });
  });

  it("dogovorPartnera: нет партнёра — undefined, нет договора — null, есть — готовая строка", async () => {
    const a = await make(null);
    const b = await make("7", "2026-12-25");
    const { db } = await import("@/lib/db");
    expect(await D.dogovorPartnera(db(), `${P}net`)).toBeUndefined();
    expect(await D.dogovorPartnera(db(), a)).toBeNull();
    expect(await D.dogovorPartnera(db(), b)).toEqual({ no: "7", date: "2026-12-25", osnovanie: "Договор № 7 от 25 декабря 2026 г." });
  });
});
