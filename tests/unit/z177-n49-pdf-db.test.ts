import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z177-n49 д на НАСТОЯЩЕЙ Postgres (TEST_DATABASE_URL): месячный счёт подписки уходит письмом с PDF из partner_sub_invoices.invoice_pdf
// вложением (application/pdf, тот же размер, имя «Счёт № N от ДД.ММ.ГГГГ.pdf»). Без SMTP — как раньше (mailed_at пусто); PDF > 5 МБ — без вложения.
// Подменён только транспорт nodemailer: настоящий sendLeadEmail, письма никуда не уходят.

const m = vi.hoisted(() => ({ sendMail: vi.fn(async () => ({ messageId: "x" })), createTransport: vi.fn() }));
vi.mock("nodemailer", () => ({ default: { createTransport: m.createTransport } }));
vi.mock("@/lib/leads/tg", () => ({ ADMIN_TG_TOKEN: () => "t", ADMIN_TG_CHAT: () => "1", tgSend: async () => ({ message_id: 1 }) }));

const URL = process.env.TEST_DATABASE_URL;
const P = "pdf49-";
const at = (d: string) => new Date(`${d}T12:00:00+03:00`);
const NOW = at("2026-12-29");

type Mail = { to: string; subject: string; text: string; attachments?: { filename: string; content: Buffer; contentType: string }[] };
const invoiceMails = (): Mail[] => (m.sendMail.mock.calls as unknown as [Mail][]).map((c) => c[0]).filter((x) => x.subject.includes("счёт №"));

let repo: typeof import("@/lib/subscription/repo");
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;

async function subscribed(): Promise<string> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email, legal_name, inn, contract_no, contract_date) values (${id}, ${"Этажи " + id}, 'live', ${id + "@x.test"}, 'ООО «Этажи»', '7202106387', 'ЭТ-4/26', '2026-12-01')`;
  const r = await repo.requestSubscription({ partnerId: id, qty: 100, day: 5, firstMonth: "2027-01", invoiceEmail: "buh@x.test", source: "email", now: NOW });
  if (!r.ok) throw new Error(`requestSubscription: ${r.error}`);
  if (!(await repo.confirmSubscription(r.id, { now: NOW, send: async () => true })).ok) throw new Error("confirm");
  return id;
}
const invoiceRow = async (id: string) => (await pg<{ invoice_no: string; size: number; mailed: boolean }[]>`select invoice_no, octet_length(invoice_pdf)::int as size, mailed_at is not null as mailed from partner_sub_invoices where partner_id = ${id}`)[0]!;

describe.skipIf(!URL)("Z177-n49 д: PDF счёта подписки вложением (real postgres)", () => {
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
    repo = await import("@/lib/subscription/repo");
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_sub_invoices where partner_id like ${P + "%"}`;
    await pg`delete from partner_subscription_changes where subscription_id in (select id from partner_subscriptions where partner_id like ${P + "%"})`;
    await pg`delete from partner_subscriptions where partner_id like ${P + "%"}`;
    await pg`delete from partner_advance where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  beforeEach(async () => {
    await clean();
    m.sendMail.mockClear();
    m.createTransport.mockReset().mockImplementation(() => ({ sendMail: m.sendMail }));
    vi.stubEnv("LEADS_SMTP_USER", "box@x.test");
    vi.stubEnv("LEADS_SMTP_PASS", "p");
  });
  afterEach(() => vi.unstubAllEnvs());
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("счёт выпущен — письмо с одним вложением application/pdf того же размера, что invoice_pdf; mailed_at стоит", async () => {
    const a = await subscribed();
    expect(await repo.runSubscriptions({ now: at("2027-01-11"), alert: false })).toMatchObject({ issued: 1, mailed: 1, mailFailed: 0 });
    const row = await invoiceRow(a);
    const [mail] = invoiceMails();
    expect(mail!.to).toBe("buh@x.test");
    expect(mail!.text).toContain("Счёт в PDF — во вложении и в кабинете: ");
    expect(mail!.attachments).toHaveLength(1);
    const f = mail!.attachments![0]!;
    expect(f.contentType).toBe("application/pdf");
    expect(f.filename).toBe(`Счёт № ${row.invoice_no} от 11.01.2027.pdf`);
    expect(row.size).toBeGreaterThan(1000);
    expect(f.content.length).toBe(row.size);
    expect(f.content.subarray(0, 5).toString("latin1")).toBe("%PDF-");
    expect(row.mailed).toBe(true);
  });

  it("без SMTP — как раньше: не падает, транспорт не создаётся, mailed_at пусто; SMTP вернулся — таймер досылает с вложением", async () => {
    const a = await subscribed();
    vi.stubEnv("LEADS_SMTP_USER", "");
    vi.stubEnv("LEADS_SMTP_PASS", "");
    expect(await repo.runSubscriptions({ now: at("2027-01-11"), alert: false })).toMatchObject({ issued: 1, mailed: 0, mailFailed: 1 });
    expect(m.createTransport).not.toHaveBeenCalled();
    expect((await invoiceRow(a)).mailed).toBe(false);
    vi.stubEnv("LEADS_SMTP_USER", "box@x.test");
    vi.stubEnv("LEADS_SMTP_PASS", "p");
    expect(await repo.runSubscriptions({ now: at("2027-01-12"), alert: false })).toMatchObject({ issued: 0, mailed: 1 });
    expect(invoiceMails()[0]!.attachments![0]!.contentType).toBe("application/pdf");
    expect((await invoiceRow(a)).mailed).toBe(true);
  });

  it("PDF больше 5 МБ — письмо без вложения, «Счёт в PDF — в кабинете»; ровно 5 МБ — вложением", async () => {
    const a = await subscribed(), b = await subscribed();
    vi.stubEnv("LEADS_SMTP_PASS", "");
    await repo.runSubscriptions({ now: at("2027-01-11"), alert: false });   // выпуск без писем
    await pg`update partner_sub_invoices set invoice_pdf = ${Buffer.alloc(5 * 1024 * 1024 + 1, 0x25)} where partner_id = ${a}`;
    await pg`update partner_sub_invoices set invoice_pdf = ${Buffer.alloc(5 * 1024 * 1024, 0x25)} where partner_id = ${b}`;
    vi.stubEnv("LEADS_SMTP_PASS", "p");
    expect(await repo.runSubscriptions({ now: at("2027-01-12"), alert: false })).toMatchObject({ mailed: 2 });
    const by = (id: string) => invoiceMails().find((x) => x.subject.includes(`№ ${id} `))!;
    const [ra, rb] = [await invoiceRow(a), await invoiceRow(b)];
    expect(by(ra.invoice_no).attachments).toBeUndefined();
    expect(by(ra.invoice_no).text).toContain("Счёт в PDF — в кабинете: ");
    expect(by(rb.invoice_no).attachments![0]!.content.length).toBe(5 * 1024 * 1024);
    expect([ra.mailed, rb.mailed]).toEqual([true, true]);
  });
});
