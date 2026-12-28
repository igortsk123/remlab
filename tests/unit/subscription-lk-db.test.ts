import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Кабинет «Подписка» (Z134, Приложение № 2): ручки /api/lk/podpiska — состояние, заявка с подтверждением, правка, отмена, переключатель уведомлений, счёт (PDF).
// Партнёр видит только своё; без входа — 401; чужой источник — 403. На НАСТОЯЩЕЙ Postgres, только при TEST_DATABASE_URL.

const mails: { to: string; subject: string; text: string }[] = [];
vi.mock("@/lib/leads/mailer", () => ({
  sendLeadEmail: async (to: string, subject: string, text: string) => {
    mails.push({ to, subject, text });
    return true;
  },
}));

const URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const P = "sublk-";

type Lib = {
  route: typeof import("@/app/api/lk/podpiska/route");
  invoice: typeof import("@/app/api/lk/podpiska/invoice/[id]/route");
  lk: typeof import("@/lib/lk/session");
  repo: typeof import("@/lib/subscription/repo");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;
const ip = () => `203.0.113.${1 + Math.floor(Math.random() * 250)}`;

async function make(withBuyer = true, withContract = true): Promise<{ id: string; cookie: string }> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  // договор в карточке есть по умолчанию: подписку без него не оформляем (Z179)
  await pg`insert into partners (id, name, mode, email, legal_name, inn, contract_no, contract_date) values (${id}, ${"Этажи " + id}, 'live', ${id + "@lksub.test"}, ${withBuyer ? "ООО «Этажи»" : null}, ${withBuyer ? "7202106387" : null}, ${withContract ? "ЭТ-2/26" : null}, ${withContract ? "2026-12-20" : null})`;
  const [s] = await pg`insert into partner_staff (partner_id, email, role) values (${id}, ${id + "@lksub.test"}, 'admin') returning id`;
  return { id, cookie: `${L.lk.LK_COOKIE}=${L.lk.signLkToken(Number(s!.id), Date.now())!}` };
}
const call = (method: "GET" | "POST" | "PATCH", cookie: string | null, body?: unknown, extra: Record<string, string> = {}) => {
  const req = new Request("https://x.test/api/lk/podpiska", {
    method, headers: { "content-type": "application/json", "x-forwarded-for": ip(), ...(cookie ? { cookie } : {}), ...extra }, ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
  return method === "GET" ? L.route.GET(req) : method === "POST" ? L.route.POST(req) : L.route.PATCH(req);
};
const dl = (cookie: string | null, id: number | string) =>
  L.invoice.GET(new Request(`https://x.test/api/lk/podpiska/invoice/${id}`, { headers: cookie ? { cookie } : {} }), { params: Promise.resolve({ id: String(id) }) });
const FORM = { qty: 250, day: 15, firstMonth: "2027-02", invoiceEmail: "buh@etazhi.test" };

describe.skipIf(!URL)("кабинет партнёра: подписка (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = OWN;
    process.env.PARTNER_API = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      route: await import("@/app/api/lk/podpiska/route"),
      invoice: await import("@/app/api/lk/podpiska/invoice/[id]/route"),
      lk: await import("@/lib/lk/session"),
      repo: await import("@/lib/subscription/repo"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_sub_invoices where partner_id like ${P + "%"}`;
    await pg`delete from partner_subscription_changes where subscription_id in (select id from partner_subscriptions where partner_id like ${P + "%"})`;
    await pg`delete from partner_subscriptions where partner_id like ${P + "%"}`;
    await pg`delete from partner_advance where partner_id like ${P + "%"}`;
    await pg`delete from partner_topup_requests where partner_id like ${P + "%"}`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
    mails.length = 0;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("без входа — 401 на все методы; чужой источник — 403; кривая форма — 400 без подписки", async () => {
    expect((await call("GET", null)).status).toBe(401);
    expect((await call("POST", null, FORM)).status).toBe(401);
    expect((await call("PATCH", null, { cancel: true })).status).toBe(401);
    expect((await dl(null, 1)).status).toBe(401);
    const a = await make();
    expect((await call("POST", a.cookie, FORM, { origin: "https://evil.example" })).status).toBe(403);
    for (const bad of [{ ...FORM, qty: 0 }, { ...FORM, day: 29 }, { ...FORM, invoiceEmail: "не-почта" }, { ...FORM, firstMonth: "2020-01" }]) {
      const r = await call("POST", a.cookie, bad);
      expect(r.status).toBe(400);
    }
    expect(((await (await call("GET", a.cookie)).json()) as { subscription: unknown }).subscription).toBeNull();
    expect(mails).toHaveLength(0);
  });

  it("заявка: подписка заведена и подтверждена, письмо ушло на почту для счетов; экран показывает цену ступени, код RL-… и ближайший счёт", async () => {
    const a = await make();
    const r = await call("POST", a.cookie, FORM);
    expect(r.status).toBe(200);
    expect(await r.json()).toMatchObject({ ok: true, firstInvoice: "2027-02-15", mailed: true });
    expect(mails).toHaveLength(1);
    expect(mails[0]!.to).toBe("buh@etazhi.test");
    expect(mails[0]!.text).toContain(`RL-${a.id}`);
    const v = (await (await call("GET", a.cookie)).json()) as { code: string; subscription: { qty: number; unit: number; sum: number; day: number; status: string; nextInvoice: string }; buyer: { inn: string } };
    expect(v.code).toBe(`RL-${a.id}`);
    expect(v.subscription).toMatchObject({ qty: 250, unit: 120, sum: 30000, day: 15, status: "active", nextInvoice: "2027-02-15" });
    expect(v.buyer.inn).toBe("7202106387");
    // вторая заявка при действующей — отказ
    const again = await call("POST", a.cookie, FORM);
    expect(again.status).toBe(400);
    expect(await again.json()).toEqual({ error: "exists" });
  });

  it("без договора подписку не оформить: 409 no_contract, строки нет; номер из тела кабинета не записывается; внесли договор — как обычно", async () => {
    const a = await make(true, false);
    for (const body of [FORM, { ...FORM, contractNo: "САМ-1", contractDate: "2026-12-20" }]) {
      const r = await call("POST", a.cookie, body);
      expect([r.status, await r.json()]).toEqual([409, { error: "no_contract" }]);
    }
    expect(Number((await pg`select count(*)::int as n from partner_subscriptions where partner_id = ${a.id}`)[0]!.n)).toBe(0);
    expect((await pg`select contract_no from partners where id = ${a.id}`)[0]!.contract_no).toBeNull();
    expect(mails.length).toBe(0);
    await pg`update partners set contract_no = 'ЭТ-4/26', contract_date = '2026-12-20' where id = ${a.id}`;
    const ok = await call("POST", a.cookie, FORM);
    expect(ok.status).toBe(200);
    expect(Number((await pg`select count(*)::int as n from partner_subscriptions where partner_id = ${a.id}`)[0]!.n)).toBe(1);
  });

  it("партнёр без данных покупателя: без названия и ИНН — отказ; с ними — подписка, данные сохранены в карточке", async () => {
    const a = await make(false);
    const no = await call("POST", a.cookie, FORM);
    expect(no.status).toBe(400);
    expect(((await no.json()) as { error: string }).error).toBe("buyer_required");
    const ok = await call("POST", a.cookie, { ...FORM, name: "ООО «Этажи»", inn: "7202106387", kpp: "720301001" });
    expect(ok.status).toBe(200);
    const [pt] = await pg`select legal_name, inn, kpp from partners where id = ${a.id}`;
    expect(pt).toMatchObject({ legal_name: "ООО «Этажи»", inn: "7202106387", kpp: "720301001" });
  });

  it("правка и отмена: ответ называет, с какого счёта действует; отмена — со следующего; повторная отмена — 404", async () => {
    const a = await make();
    await call("POST", a.cookie, FORM);
    const r = await call("PATCH", a.cookie, { qty: 500 });
    expect(r.status).toBe(200);
    const j = (await r.json()) as { ok: boolean; effectiveDate: string };
    expect(j.ok).toBe(true);
    expect(j.effectiveDate).toBe("2027-02-15");   // первый счёт ещё далеко (больше 5 рабочих дней) — с него
    const v = (await (await call("GET", a.cookie)).json()) as { subscription: { qty: number } };
    expect(v.subscription.qty).toBe(500);
    const c = await call("PATCH", a.cookie, { cancel: true });
    expect(c.status).toBe(200);
    expect(await c.json()).toMatchObject({ ok: true, effectiveDate: "2027-02-15" });
    const after = (await (await call("GET", a.cookie)).json()) as { subscription: { status: string; scheduled: { fromMonth: string; cancel?: boolean }[] } };
    expect(after.subscription.scheduled.some((x) => x.cancel === true)).toBe(true);   // отмена записана в график: счёт 15 февраля уже не выставится
    expect((await call("PATCH", a.cookie, { qty: 0 })).status).toBe(400);
  });

  it("переключатель уведомлений: выключили — low_mail=false в карточке, включили — снова true; без подписки тоже работает", async () => {
    const a = await make();
    expect(((await (await call("GET", a.cookie)).json()) as { lowMail: boolean }).lowMail).toBe(true);
    expect((await call("PATCH", a.cookie, { lowMail: false })).status).toBe(200);
    expect((await pg`select low_mail from partners where id = ${a.id}`)[0]!.low_mail).toBe(false);
    expect(((await (await call("GET", a.cookie)).json()) as { lowMail: boolean }).lowMail).toBe(false);
    expect((await call("PATCH", a.cookie, { lowMail: true })).status).toBe(200);
    expect((await pg`select low_mail from partners where id = ${a.id}`)[0]!.low_mail).toBe(true);
  });

  it("счёт подписки: свой скачивается PDF-файлом, чужой и несуществующий — 404", async () => {
    const a = await make();
    const b = await make();
    await call("POST", a.cookie, FORM);
    await L.repo.runSubscriptions({ now: new Date("2027-02-15T12:00:00+03:00"), send: async () => true });
    const [inv] = await pg`select id from partner_sub_invoices where partner_id = ${a.id} limit 1`;
    expect(inv).toBeTruthy();
    const ok = await dl(a.cookie, Number(inv!.id));
    expect(ok.status).toBe(200);
    expect(ok.headers.get("content-type")).toBe("application/pdf");
    const bytes = Buffer.from(await ok.arrayBuffer());
    expect(bytes.subarray(0, 5).toString()).toBe("%PDF-");
    expect((await dl(b.cookie, Number(inv!.id))).status).toBe(404);
    expect((await dl(a.cookie, 99999999)).status).toBe(404);
    expect((await dl(a.cookie, "abc")).status).toBe(404);
    const v = (await (await call("GET", a.cookie)).json()) as { invoices: { id: number; qty: number; status: string }[] };
    expect(v.invoices).toHaveLength(1);
    expect(v.invoices[0]).toMatchObject({ qty: 250, status: "open" });
  });
});
