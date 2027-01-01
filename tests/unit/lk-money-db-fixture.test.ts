import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { MONEY_PREFIX, assertLocalTestDb, moneyDbUrl, moneyId, openMoneyDb, type MoneyDb } from "./lk-money-fixture";

// Самопроверка заготовки денежных тестов (план Астры №061): без базы — адрес и id; с TEST_DATABASE_URL (пустая локальная база) —
// создаются только наши искусственные строки, чужие не трогаются, стирается только наше, схема накатывается повторно.

describe("заготовка денежных тестов: защита без базы", () => {
  it("не локальный адрес базы — отказ до первого запроса", () => {
    for (const u of ["postgres://u@db.example.com:5432/x", "postgres://u@10.0.0.5/x", "postgres://u@remlab-prod.internal/remlab", "не адрес"]) {
      expect(() => assertLocalTestDb(u), u).toThrow();
    }
  });
  it("локальные адреса проходят", () => {
    for (const u of ["postgres://remlab@127.0.0.1:55214/a", "postgres://remlab:test@localhost:5432/remlab", "postgres://remlab@[::1]:5432/a"]) {
      expect(() => assertLocalTestDb(u), u).not.toThrow();
    }
  });
  it("id компании всегда с приставкой и подходит под partners.id", () => {
    expect(moneyId("a1")).toBe(`${MONEY_PREFIX}a1`);
    expect(moneyId(`${MONEY_PREFIX}a1`)).toBe(`${MONEY_PREFIX}a1`);
    expect(() => moneyId("Большая Буква")).toThrow();
    expect(() => moneyId("x".repeat(60))).toThrow();
  });
});

const URL = moneyDbUrl();
const FOREIGN = "zzz-chuzhoj-lkm";   // «чужая» компания: после нашей чистки она обязана остаться

describe.skipIf(!URL)("заготовка денежных тестов: на настоящей пустой Postgres", () => {
  let db: MoneyDb;
  beforeAll(async () => {
    db = await openMoneyDb(URL);
    await db.sql`delete from partner_limit_ledger where partner_id = ${FOREIGN}`;
    await db.sql`delete from partners where id = ${FOREIGN}`;
    await db.sql`insert into partners (id, name) values (${FOREIGN}, 'чужая, не наша')`;
    await db.sql`insert into partner_limit_ledger (partner_id, kind, qty) values (${FOREIGN}, 'test', 5)`;
  }, 120_000);
  afterAll(async () => {
    if (!db) return;
    await db.sql`delete from partner_limit_ledger where partner_id = ${FOREIGN}`;
    await db.sql`delete from partners where id = ${FOREIGN}`;
    await db.close();
  });

  it("заводит искусственные компании, пакеты, задания и счета — все с нашей приставкой", async () => {
    const a = await db.company("a1");
    const b = await db.company("b1", { mode: "live" });
    const s = await db.staff(a, "accountant");
    await db.pack(a, { qty: 10 });
    await db.pack(b, { qty: 40, kind: "paid", priceRub: 100 });
    const j = await db.job(a, "j1", { staffId: s });
    await db.reserve(a, j);
    await db.invoice(b, { qty: 40, unitRub: 100 });

    const partners = await db.sql`select id, name, email from partners where id like ${MONEY_PREFIX + "%"} order by id`;
    expect(partners.map((r) => r.id)).toEqual([a, b]);
    expect(partners.every((r) => String(r.name).startsWith("ЛКМ ") && String(r.email).endsWith("@example.test"))).toBe(true);
    const jobs = await db.sql`select id, partner_id from trial_jobs where id like ${MONEY_PREFIX + "%"}`;
    expect(jobs.map((r) => [r.id, r.partner_id])).toEqual([[j, a]]);
    const inv = await db.sql`select qty, unit_rub, sum_rub, status from partner_topup_requests where partner_id = ${b}`;
    expect(inv.map((r) => [r.qty, r.unit_rub, r.sum_rub, r.status])).toEqual([[40, 100, 4000, "open"]]);
    // вне нашей приставки не появилось ничего нового: чужая компания и её 5 остались как были
    expect(Number((await db.sql`select count(*)::int as n from partners where id not like ${MONEY_PREFIX + "%"} and id = ${FOREIGN}`)[0]!.n)).toBe(1);
    expect(await db.sql`select id from partners where id not like ${MONEY_PREFIX + "%"} and name like 'ЛКМ%'`).toHaveLength(0);
    expect(await db.leftovers()).toBeGreaterThan(0);
  });

  it("остаток считается по журналу: пакет, резерв (−1), списание (0), возврат (+1)", async () => {
    const p = await db.company("bal");
    await db.pack(p, { qty: 10, kind: "paid" });
    expect(await db.balance(p)).toBe(10);
    const j1 = await db.job(p, "bal1");
    await db.reserve(p, j1);
    expect(await db.balance(p)).toBe(9);
    await db.settle(p, j1, "charge");
    expect(await db.balance(p)).toBe(9);
    const j2 = await db.job(p, "bal2");
    await db.reserve(p, j2);
    await db.settle(p, j2, "refund");
    expect(await db.balance(p)).toBe(9);
    // правило журнала на задание — один резерв: повтор не проходит (проверяет сама схема, заготовка её не обходит)
    await expect(db.reserve(p, j1)).rejects.toThrow();
  });

  it("чужую компанию заготовка не заводит, не пополняет и не читает", async () => {
    await expect(db.pack(FOREIGN, { qty: 1 })).rejects.toThrow(/не наша/);
    await expect(db.job(FOREIGN, "x")).rejects.toThrow(/не наша/);
    await expect(db.balance(FOREIGN)).rejects.toThrow(/не наша/);
    await expect(db.company("Чужая")).rejects.toThrow();
  });

  it("чистка стирает только наше по всем таблицам с partner_id и не задевает чужое", async () => {
    expect(await db.leftovers()).toBeGreaterThan(0);
    await db.wipe();
    expect(await db.leftovers()).toBe(0);
    expect(Number((await db.sql`select coalesce(sum(qty), 0)::int as n from partner_limit_ledger where partner_id = ${FOREIGN}`)[0]!.n)).toBe(5);
    expect(await db.sql`select id from partners where id = ${FOREIGN}`).toHaveLength(1);
  });

  it("схема накатывается второй раз и после закрытия база снова чистая", async () => {
    const a = await db.company("again");
    await db.pack(a, { qty: 3 });
    await db.close();
    db = await openMoneyDb(URL);
    expect(await db.leftovers()).toBe(0);
    expect(await db.sql`select id from partners where id = ${FOREIGN}`).toHaveLength(1);
  }, 120_000);
});
