import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import type { Sql } from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { LK_COMPANIES, cleanupLkRoles, seedLkRoles, type SeededLk } from "../../e2e/fixtures/lk-roles";
import {
  LK_MONEY_PLAN, SAFE_DAYS_BEFORE_EXPIRY, cleanupLkMoney, expectedMoney, expiryOf, jobIdOf, ledgerEvents, seedLkMoney, validateCompanyMoney,
  type CompanyMoney, type LedgerEvent,
} from "../../e2e/fixtures/lk-money";

// Общая подготовка денежных данных кабинета (Z3481, план Астры №140): «Создаются тестовые остатки, счета и история с заданным итогом».
// Первая часть — без базы (итоги плана, правила журнала, проверка плана, охранники); вторая — на пустой настоящей Postgres (TEST_DATABASE_URL, иначе пропускается):
// кабинет (limitView / packsOf / ledgerOf — настоящий код) должен показать ровно те числа, что задал план, а чтение не должно дописывать строк.

const NOW = new Date("2026-12-31T12:00:00.000Z");
const clone = (c: CompanyMoney): CompanyMoney => structuredClone(c);
const mkEnv = (o: Record<string, string | undefined>): NodeJS.ProcessEnv => o as unknown as NodeJS.ProcessEnv;
const ALFA = LK_COMPANIES.alfa.id;
const BETA = LK_COMPANIES.beta.id;

describe("lk-money: итог плана без базы", () => {
  it("план по умолчанию годен: у обеих компаний ошибок нет", () => {
    expect(validateCompanyMoney(LK_MONEY_PLAN.alfa, NOW)).toEqual([]);
    expect(validateCompanyMoney(LK_MONEY_PLAN.beta, NOW)).toEqual([]);
  });

  it("Альфа: остаток 23, начислено 168, в резерве 3, списано 101, возвращено 2, сгорело 40, оплачено 18 000, 216 строк", () => {
    const m = expectedMoney(LK_MONEY_PLAN.alfa, ALFA, NOW);
    expect(m).toMatchObject({ remaining: 23, total: 168, reserved: 3, charged: 101, refunded: 2, burned: 40, paidRub: 18000, ledgerRows: 216 });
    expect(m.packLeft).toEqual({ "a-old": 0, "a-test": 0, "a-paid": 17, "a-comp": 4 });
    expect(m.byKind).toEqual({ paid: 2, test: 1, comp: 1, reserve: 106, charge: 101, refund: 2, adjust: 2, expire: 1 });
    expect(m.invoices).toEqual({ open: 1, done: 1, cancelled: 1, doneSumRub: 6000, openSumRub: 11000 });
  });

  it("Бета: остаток 14, начислено 20, в резерве 1, списано 5, оплачено 3 000, 12 строк, один оплаченный счёт", () => {
    const m = expectedMoney(LK_MONEY_PLAN.beta, BETA, NOW);
    expect(m).toMatchObject({ remaining: 14, total: 20, reserved: 1, charged: 5, refunded: 0, burned: 0, paidRub: 3000, ledgerRows: 12 });
    expect(m.packLeft).toEqual({ "b-paid": 14 });
    expect(m.invoices).toEqual({ open: 0, done: 1, cancelled: 0, doneSumRub: 3000, openSumRub: 0 });
  });

  it("компании не похожи: ни одно итоговое число Беты не совпадает с Альфой — смешение видно сразу", () => {
    const a = expectedMoney(LK_MONEY_PLAN.alfa, ALFA, NOW);
    const b = expectedMoney(LK_MONEY_PLAN.beta, BETA, NOW);
    for (const k of ["remaining", "total", "reserved", "charged", "paidRub", "ledgerRows"] as const) expect(a[k]).not.toBe(b[k]);
    const ja = new Set(ledgerEvents(LK_MONEY_PLAN.alfa, ALFA, NOW).map((e) => e.jobId).filter(Boolean));
    for (const e of ledgerEvents(LK_MONEY_PLAN.beta, BETA, NOW)) expect(ja.has(e.jobId)).toBe(false);
  });

  it("итог не зависит от дня запуска: тот же план на другую дату — те же числа (возраст задан в днях назад)", () => {
    const later = new Date("2027-03-05T03:00:00.000Z");
    expect(expectedMoney(LK_MONEY_PLAN.alfa, ALFA, later)).toEqual(expectedMoney(LK_MONEY_PLAN.alfa, ALFA, NOW));
    expect(expectedMoney(LK_MONEY_PLAN.beta, BETA, later)).toEqual(expectedMoney(LK_MONEY_PLAN.beta, BETA, NOW));
  });

  it("строки журнала подчиняются тем же проверкам, что и таблица (067/079/084): вид, знак, номер задания, пакет, причина", () => {
    for (const [co, id] of [["alfa", ALFA], ["beta", BETA]] as const) {
      for (const e of ledgerEvents(LK_MONEY_PLAN[co], id, NOW)) {
        const ok =
          (["test", "paid", "comp"].includes(e.kind) && e.qty > 0 && e.jobId === null && e.expiresAt !== null) ||
          (e.kind === "reserve" && e.qty === -1 && e.jobId !== null && e.packKey !== null) ||
          (e.kind === "charge" && e.qty === 0 && e.jobId !== null) ||
          (e.kind === "refund" && e.qty === 1 && e.jobId !== null && e.packKey !== null) ||
          (e.kind === "adjust" && e.qty !== 0 && e.jobId === null && (e.note ?? "").trim().length >= 3) ||
          (e.kind === "expire" && e.qty < 0 && e.jobId === null && e.packKey !== null);
        expect(ok, `${id}: ${e.kind} ${e.qty}`).toBe(true);
      }
    }
  });

  it("порядок: по времени, пакет раньше своих списаний, резерв раньше расчёта; у каждого расчёта есть свой резерв, у резерва — не больше одного расчёта", () => {
    const ev = ledgerEvents(LK_MONEY_PLAN.alfa, ALFA, NOW);
    for (let i = 1; i < ev.length; i++) expect(ev[i]!.at.getTime()).toBeGreaterThanOrEqual(ev[i - 1]!.at.getTime());
    const at = (f: (e: LedgerEvent) => boolean) => ev.findIndex(f);
    for (const key of ["a-old", "a-test", "a-paid", "a-comp"]) {
      const pack = at((e) => e.packKey === key && ["test", "paid", "comp"].includes(e.kind));
      const firstUse = at((e) => e.packKey === key && e.kind === "reserve");
      expect(pack).toBeGreaterThanOrEqual(0);
      expect(pack).toBeLessThan(firstUse);
    }
    const reserves = new Map(ev.filter((e) => e.kind === "reserve").map((e) => [e.jobId!, e]));
    expect(reserves.size).toBe(106);
    const settled = ev.filter((e) => e.kind === "charge" || e.kind === "refund");
    expect(new Set(settled.map((e) => e.jobId)).size).toBe(settled.length);
    for (const s of settled) expect(reserves.get(s.jobId!)!.at.getTime()).toBeLessThan(s.at.getTime());
  });

  it("сгорание: только у пакета с вышедшим сроком — одна строка `expire` на весь остаток (−40), в день срока; живые пакеты не сгорают", () => {
    const ex = ledgerEvents(LK_MONEY_PLAN.alfa, ALFA, NOW).filter((e) => e.kind === "expire");
    expect(ex).toHaveLength(1);
    expect(ex[0]).toMatchObject({ qty: -40, packKey: "a-old" });
    expect(ex[0]!.at.getTime()).toBe(expiryOf(new Date(NOW.getTime() - 400 * 86_400_000)).getTime());
    expect(ledgerEvents(LK_MONEY_PLAN.beta, BETA, NOW).some((e) => e.kind === "expire")).toBe(false);
  });

  it("проверка плана: каждая поломка даёт свою понятную ошибку", () => {
    const err = (mut: (c: CompanyMoney) => void, base = LK_MONEY_PLAN.alfa): string => {
      const c = clone(base);
      mut(c);
      return validateCompanyMoney(c, NOW).join(" | ");
    };
    expect(err((c) => { c.packs[1]!.key = "a-old"; })).toMatch(/пакеты: ключ «a-old» повторяется/);
    expect(err((c) => { c.jobs[0]!.pack = "нет"; })).toMatch(/нет пакета «нет»/);
    expect(err((c) => { c.jobs[2]!.count = 70; })).toMatch(/списано больше размера/);
    expect(err((c) => { c.jobs[2]!.ageHours = 24 * 31; })).toMatch(/старше пакета a-paid/);
    expect(err((c) => { c.jobs[0]!.ageHours = 24 * 10; })).toMatch(/после сгорания пакета a-old/);
    expect(err((c) => { c.jobs[2]!.ageHours = 0; })).toMatch(/ageHours ≥ 1/);
    expect(err((c) => { c.packs[2]!.ageDays = 350; c.jobs = c.jobs.filter((j) => j.pack !== "a-paid"); c.invoices = c.invoices.filter((i) => i.status !== "done"); })).toMatch(new RegExp(`≤ ${SAFE_DAYS_BEFORE_EXPIRY} дн`));
    expect(err((c) => { c.invoices[1]!.status = "open"; })).toMatch(/открытый у компании только один/);
    expect(err((c) => { c.invoices[0]!.qty = 49; })).toMatch(/размер и цена не совпадают с пакетом a-paid/);
    expect(err((c) => { c.invoices[0]!.pack = undefined; })).toMatch(/привязан к оплаченному пакету/);
    expect(err((c) => { c.invoices[1]!.no = c.invoices[0]!.no; })).toMatch(/счета \(номер\): ключ/);
    expect(err((c) => { c.adjusts[0]!.note = "ab"; })).toMatch(/причина 3…200/);
    expect(err((c) => { c.adjusts[0]!.qty = 0; })).toMatch(/qty целое и не 0/);
    expect(err((c) => { c.packs[0]!.priceRub = null; })).toMatch(/нужна цена/);
  });

  it("охранники: чужой адрес, боевой режим и негодный план — отказ до любого запроса в базу", async () => {
    let touched = 0;
    const boom = new Proxy(function () { /* шаблонный вызов */ }, { apply: () => { touched++; throw new Error("pg тронут"); }, get: () => { touched++; throw new Error("pg тронут"); } }) as unknown as Sql;
    const lk = {} as SeededLk;
    await expect(seedLkMoney(boom, lk, { env: mkEnv({ TEST_DATABASE_URL: "postgres://u@db.example.com/x" }) })).rejects.toThrow(/чужом адресе/);
    await expect(seedLkMoney(boom, lk, { env: mkEnv({}) })).rejects.toThrow(/нет TEST_DATABASE_URL/);
    await expect(seedLkMoney(boom, lk, { env: mkEnv({ TEST_DATABASE_URL: "postgres://u@127.0.0.1/x", NODE_ENV: "production" }) })).rejects.toThrow(/production/);
    await expect(cleanupLkMoney(boom, mkEnv({ TEST_DATABASE_URL: "postgres://u@db.example.com/x" }))).rejects.toThrow(/чужом адресе/);
    const bad = structuredClone(LK_MONEY_PLAN);
    bad.alfa.jobs[0]!.pack = "нет";
    await expect(seedLkMoney(boom, lk, { plan: bad, env: mkEnv({ TEST_DATABASE_URL: "postgres://u@127.0.0.1/x" }) })).rejects.toThrow(/план не годен/);
    expect(touched).toBe(0);
  });

  it("номер задания несёт метку компании и не повторяется между компаниями", () => {
    expect(jobIdOf(ALFA, "j-paid-1", 0)).toBe("e2e-lk-alfa-j-paid-1-1");
    expect(jobIdOf(BETA, "j-paid-1", 0)).not.toBe(jobIdOf(ALFA, "j-paid-1", 0));
  });
});

const URL = process.env.TEST_DATABASE_URL;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
type Lib = { limit: typeof import("@/lib/partner-api/limit"); srok: typeof import("@/lib/partner-api/srok"); ledger: typeof import("@/lib/lk/ledger") };
let L: Lib;
const DBENV = mkEnv({ TEST_DATABASE_URL: URL, TRIAL_OWN_KEY: "m".repeat(40) });
const OTHER = "zz-lk-money-other";

describe.skipIf(!URL)("lk-money: seed на пустой настоящей Postgres, кабинет показывает заданный итог", () => {
  let lk: SeededLk;
  const count = async (table: string, ids: string[]) => Number((await pg.unsafe(`select count(*)::int as n from ${table} where partner_id = any($1)`, [ids]))[0]!.n);
  const own = [ALFA, BETA];
  const rowsOf = async () => ({
    ledger: await count("partner_limit_ledger", own),
    topup: await count("partner_topup_requests", own),
    notice: await count("partner_limit_notice", own),
  });

  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = DBENV.TRIAL_OWN_KEY;
    process.env.PARTNER_API = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = { limit: await import("@/lib/partner-api/limit"), srok: await import("@/lib/partner-api/srok"), ledger: await import("@/lib/lk/ledger") };
    await cleanupLkMoney(pg, DBENV);
    await cleanupLkRoles(pg, DBENV);
    lk = await seedLkRoles(pg, DBENV);
  }, TRIAL_DB_LOCK_WAIT_MS);

  afterAll(async () => {
    if (dbLock) {
      await pg`delete from partner_limit_ledger where partner_id = ${OTHER}`;
      await pg`delete from partner_topup_requests where partner_id = ${OTHER}`;
      await pg`delete from partners where id = ${OTHER}`;
      await cleanupLkMoney(pg, DBENV);
      await cleanupLkRoles(pg, DBENV);
    }
    await pg?.end();
    await dbLock?.release();
  });

  it("seed: строк в журнале 216 и 12, счетов 3 и 1; второй seed — те же числа, не удвоение", async () => {
    const a = await seedLkMoney(pg, lk, { env: DBENV, now: new Date() });
    expect(await rowsOf()).toEqual({ ledger: 228, topup: 4, notice: 0 });
    expect(await count("partner_limit_ledger", [ALFA])).toBe(216);
    expect(await count("partner_limit_ledger", [BETA])).toBe(12);
    const b = await seedLkMoney(pg, lk, { env: DBENV, now: new Date() });
    expect(await rowsOf()).toEqual({ ledger: 228, topup: 4, notice: 0 });
    expect(b.byCompany.alfa.expected).toEqual(a.byCompany.alfa.expected);
    expect(Object.keys(a.byCompany.alfa.packs)).toEqual(["a-old", "a-test", "a-paid", "a-comp"]);
  });

  it("кабинет (настоящий limitView): остаток, начислено и резерв — как в плане; Альфа и Бета не смешаны", async () => {
    const a = await L.limit.limitView(ALFA);
    const b = await L.limit.limitView(BETA);
    expect(a).toMatchObject({ remaining: 23, total: 168, reserved: 3 });
    expect(b).toMatchObject({ remaining: 14, total: 20, reserved: 1 });
  });

  it("пакеты (настоящий packsOf): остаток каждого, сгоревшее 40 только у старого; чтение ничего не дописывает", async () => {
    const before = await rowsOf();
    const s = await seedLkMoney(pg, lk, { env: DBENV, now: new Date() });
    const packs = await L.srok.packsOf(ALFA);
    const left = (key: string) => packs.find((p) => p.id === s.byCompany.alfa.packs[key]!.ledgerId)!;
    expect(left("a-old")).toMatchObject({ left: 0, burned: 40, kind: "paid", qty: 100, price: 120 });
    expect(left("a-test")).toMatchObject({ left: 0, burned: 0, kind: "test" });
    expect(left("a-paid")).toMatchObject({ left: 17, burned: 0, qty: 50 });
    expect(left("a-comp")).toMatchObject({ left: 4, kind: "comp" });
    await L.limit.limitView(ALFA);
    await L.limit.limitView(BETA);
    await L.srok.packsOf(BETA);
    expect(await rowsOf()).toEqual(before);
    const next = await L.srok.nextExpiry(ALFA);
    expect(next).toEqual({ at: s.byCompany.alfa.packs["a-paid"]!.expiresAt.replace(/\.\d{3}Z$/, "Z"), qty: 17 });
  });

  it("история (настоящий ledgerOf): 115 строк без нулевых «списано», остаток после последней строки = 23, оплата показывает номер счёта и платёжку", async () => {
    const h = await L.ledger.ledgerOf(ALFA, { filter: "all", month: "", limit: 500 });
    expect(h.total).toBe(115);
    expect(h.balance).toBe(23);
    expect(h.rows[0]!.balance).toBe(23);
    expect(h.rows.reduce((s, r) => s + r.qty, 0)).toBe(23);
    const paid = h.rows.filter((r) => r.kind === "paid");
    expect(paid).toHaveLength(2);
    expect(paid.map((r) => r.basis).sort()).toEqual(["Платный пакет", "Счёт № E2E-ALFA-0001 · платёжка № E2E-PP-ALFA-0001"].sort());
    expect(h.rows.find((r) => r.kind === "expire")!.title).toBe("Сгорело 40 (тест)");
    expect(h.rows.filter((r) => r.kind === "refund")).toHaveLength(2);
    const hb = await L.ledger.ledgerOf(BETA, { filter: "all", month: "", limit: 500 });
    expect(hb.total).toBe(7);
    expect(hb.balance).toBe(14);
    expect(hb.rows[0]!.balance).toBe(14);
  });

  it("счета: статусы, суммы, номера; оплаченный привязан к строке своего пакета; открытый один", async () => {
    const s = await seedLkMoney(pg, lk, { env: DBENV, now: new Date() });
    const inv = await pg`select invoice_no, status, qty, unit_rub, sum_rub, topup_ledger_id, closed_at, staff_id from partner_topup_requests where partner_id = ${ALFA} order by invoice_no`;
    expect(inv.map((r) => [r.invoice_no, r.status, Number(r.sum_rub)])).toEqual([["E2E-ALFA-0001", "done", 6000], ["E2E-ALFA-0002", "open", 11000], ["E2E-ALFA-0003", "cancelled", 2500]]);
    expect(Number(inv[0]!.topup_ledger_id)).toBe(s.byCompany.alfa.packs["a-paid"]!.ledgerId);
    expect(inv[1]!.closed_at).toBeNull();
    expect(inv.filter((r) => r.status !== "open").every((r) => r.closed_at !== null)).toBe(true);
    expect(Number(inv[0]!.staff_id)).toBe(lk.get("alfa", "admin").staffId);
    const bi = await pg`select invoice_no, status from partner_topup_requests where partner_id = ${BETA}`;
    expect(bi.map((r) => [r.invoice_no, r.status])).toEqual([["E2E-BETA-0001", "done"]]);
  });

  it("автор строк: у списаний — вход нужной роли своей компании (не чужой); у пакетов и корректировок автора нет", async () => {
    const r = await pg`select kind, staff_id from partner_limit_ledger where partner_id = ${ALFA} and kind in ('reserve', 'paid', 'adjust')`;
    const alfaStaff = new Set((["agent-full", "agent-try"] as const).map((k) => lk.get("alfa", k).staffId));
    for (const x of r) {
      if (x.kind === "reserve") expect(alfaStaff.has(Number(x.staff_id))).toBe(true);
      else expect(x.staff_id).toBeNull();
    }
    const rb = await pg`select staff_id from partner_limit_ledger where partner_id = ${BETA} and kind = 'reserve'`;
    for (const x of rb) expect(Number(x.staff_id)).toBe(lk.get("beta", "agent-full").staffId);
  });

  it("нет компании — отказ с подсказкой; seed не пишет в базу", async () => {
    await cleanupLkMoney(pg, DBENV);
    await cleanupLkRoles(pg, DBENV);
    await expect(seedLkMoney(pg, lk, { env: DBENV })).rejects.toThrow(/сначала seedLkRoles/);
    expect(await rowsOf()).toEqual({ ledger: 0, topup: 0, notice: 0 });
    lk = await seedLkRoles(pg, DBENV);
  });

  it("cleanup: убирает всё денежное тестовых компаний (и то, что дописал кабинет), чужая компания и её деньги остаются", async () => {
    await seedLkMoney(pg, lk, { env: DBENV, now: new Date() });
    await pg`insert into partners (id, name, mode) values (${OTHER}, 'Чужая компания', 'test') on conflict (id) do nothing`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${OTHER}, 'test', 10)`;
    await pg`insert into partner_topup_requests (partner_id, qty, unit_rub, sum_rub) values (${OTHER}, 5, 100, 500)`;
    await pg`insert into partner_limit_notice (partner_id, pack_id, qty, expires_at) values (${ALFA}, 999999, 1, now())`;
    await cleanupLkMoney(pg, DBENV);
    expect(await rowsOf()).toEqual({ ledger: 0, topup: 0, notice: 0 });
    expect(await count("partner_limit_ledger", [OTHER])).toBe(1);
    expect(await count("partner_topup_requests", [OTHER])).toBe(1);
    expect(await pg`select id from partners where id = any(${own})`).toHaveLength(2);
  });
});
