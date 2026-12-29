import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z177-n49, добавка, на НАСТОЯЩЕЙ Postgres (TEST_DATABASE_URL): «Админ → Подписки» — ближайший счёт с пояснением о переносе, договор словами,
// «Письмо не отправлено» у выпущенного счёта без mailed_at (и пометка уходит, когда таймер дослал письмо); карточка партнёра — причина остановки/возврата.

vi.mock("@/lib/leads/mailer", () => ({ sendLeadEmail: async () => true }));
vi.mock("@/lib/leads/tg", () => ({ ADMIN_TG_TOKEN: () => "t", ADMIN_TG_CHAT: () => "1", tgSend: async () => ({ message_id: 1 }) }));

const URL = process.env.TEST_DATABASE_URL;
const P = "dob49-";
const at = (d: string) => new Date(`${d}T12:00:00+03:00`);
const NOW = at("2026-12-29");

type Lib = { repo: typeof import("@/lib/subscription/repo"); admin: typeof import("@/lib/subscription/admin"); nach: typeof import("@/lib/admin/nachisleniya") };
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;

async function partner(): Promise<string> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email, legal_name, inn, contract_no, contract_date) values (${id}, ${"Этажи " + id}, 'live', ${id + "@x.test"}, 'ООО «Этажи»', '7202106387', 'ЭТ-3/26', '2026-12-01')`;
  return id;
}
async function subscribe(partnerId: string, day: number): Promise<number> {
  const r = await L.repo.requestSubscription({ partnerId, qty: 100, day, firstMonth: "2027-01", invoiceEmail: "buh@x.test", source: "email", now: NOW });
  if (!r.ok) throw new Error(`requestSubscription: ${r.error}`);
  const c = await L.repo.confirmSubscription(r.id, { now: NOW, send: async () => true });
  if (!c.ok) throw new Error("confirmSubscription");
  return r.id;
}
const card = async (id: string, now = NOW) => (await L.admin.adminOverview(now)).subs.find((s) => s.partnerId === id)!;

describe.skipIf(!URL)("Z177-n49 добавка: «Админ → Подписки» и карточка партнёра (real postgres)", () => {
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
    L = { repo: await import("@/lib/subscription/repo"), admin: await import("@/lib/subscription/admin"), nach: await import("@/lib/admin/nachisleniya") };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_sub_invoices where partner_id like ${P + "%"}`;
    await pg`delete from partner_subscription_changes where subscription_id in (select id from partner_subscriptions where partner_id like ${P + "%"})`;
    await pg`delete from partner_subscriptions where partner_id like ${P + "%"}`;
    await pg`delete from partner_advance where partner_id like ${P + "%"}`;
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

  it("число 5 (каникулы): ближайший счёт 11.01.2027 и пояснение «5-е — нерабочий день…»; число 13 — без пояснения; договор словами", async () => {
    const a = await partner(), b = await partner();
    await subscribe(a, 5);
    await subscribe(b, 13);
    expect(await card(a)).toMatchObject({ nextInvoice: "2027-01-11", nextNote: "5-е — нерабочий день, перенесли на ближайший рабочий", contract: "№ ЭТ-3/26 от 1 декабря 2026" });
    expect(await card(b)).toMatchObject({ nextInvoice: "2027-01-13", nextNote: null });
    // кабинет партнёра считает тот же день
    expect((await L.repo.subscriptionView(a, NOW)).subscription!.nextInvoice).toBe("2027-01-11");
  });

  it("счёт выпущен, письмо не ушло — mailed false («Письмо не отправлено»); таймер дослал — пометки нет; ближайший — следующий месяц", async () => {
    const a = await partner();
    await subscribe(a, 5);
    const r1 = await L.repo.runSubscriptions({ now: at("2027-01-11"), send: async () => false, alert: false });
    expect(r1).toMatchObject({ issued: 1, mailFailed: 1 });
    const c1 = await card(a, at("2027-01-11"));
    expect(c1.openInvoices).toHaveLength(1);
    expect(c1.openInvoices[0]!.mailed).toBe(false);
    expect((await pg`select mailed_at from partner_sub_invoices where partner_id = ${a}`)[0]!.mailed_at).toBeNull();
    expect(c1.nextInvoice).toBe("2027-02-05");   // 5 февраля 2027 — пятница, рабочий
    expect(c1.nextNote).toBeNull();
    const r2 = await L.repo.runSubscriptions({ now: at("2027-01-12"), send: async () => true, alert: false });
    expect(r2).toMatchObject({ issued: 0, mailed: 1 });
    expect((await card(a, at("2027-01-12"))).openInvoices[0]!.mailed).toBe(true);
  });

  it("отменённая подписка — ближайшего счёта нет", async () => {
    const a = await partner();
    const sid = await subscribe(a, 13);
    const ch = await L.repo.changeSubscription({ subscriptionId: sid, partnerId: a, cancel: true, source: "email", now: NOW, send: async () => true });
    expect(ch.ok).toBe(true);
    await L.repo.runSubscriptions({ now: at("2027-01-13"), send: async () => true, alert: false });
    expect(await card(a, at("2027-01-13"))).toMatchObject({ nextInvoice: null, nextNote: null });
  });

  it("карточка партнёра: «Остановлен ДД.ММ: причина …» → «Возвращён ДД.ММ (был остановлен …)»; не останавливали — null", async () => {
    const a = await partner();
    expect((await L.nach.summaryOf(a))!.accessNote).toBeNull();
    const dd = new Intl.DateTimeFormat("ru-RU", { day: "2-digit", month: "2-digit", timeZone: "Europe/Moscow" }).format(new Date());
    expect(await L.nach.setAccess(a, true, "долг по счёту № 12", "owner")).toMatchObject({ ok: true, changed: true });
    expect((await L.nach.summaryOf(a))!.accessNote).toBe(`Остановлен ${dd}: причина долг по счёту № 12`);
    expect(await L.nach.setAccess(a, false, "", "owner")).toMatchObject({ ok: true, changed: true });
    expect((await L.nach.summaryOf(a))!.accessNote).toBe(`Возвращён ${dd} (был остановлен ${dd}: причина долг по счёту № 12)`);
  });
});
