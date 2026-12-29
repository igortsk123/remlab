import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// «Админ → Подписки» (Z134, Приложение № 2) на НАСТОЯЩЕЙ Postgres: только владелец (нет входа — 404, чужой источник — 403); оформить по письму, изменить, отменить;
// выписка 1С → зачисление и список «разобрать»; ручное зачисление, «наибольшее целое», аванс и его возврат. Только при TEST_DATABASE_URL.

const mails: { to: string; subject: string }[] = [];
vi.mock("@/lib/leads/mailer", () => ({
  sendLeadEmail: async (to: string, subject: string) => {
    mails.push({ to, subject });
    return true;
  },
}));

const URL = process.env.TEST_DATABASE_URL;
const KEY = "o".repeat(40);
const P = "subad-";
const OUR_INN = "420221376189";

type Lib = {
  route: typeof import("@/app/api/admin/podpiski/route");
  vyp: typeof import("@/app/api/admin/podpiski/vypiska/route");
  session: typeof import("@/lib/admin/session");
  repo: typeof import("@/lib/subscription/repo");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;

const owner = () => `${L.session.ADMIN_COOKIE}=${L.session.signAdminToken(Date.now())!}`;
const post = (body: unknown, cookie: string | null = owner(), extra: Record<string, string> = {}) =>
  L.route.POST(new Request("https://x.test/api/admin/podpiski", { method: "POST", headers: { "content-type": "application/json", ...(cookie ? { cookie } : {}), ...extra }, body: JSON.stringify(body) }));
const get = (cookie: string | null = owner()) => L.route.GET(new Request("https://x.test/api/admin/podpiski", { headers: cookie ? { cookie } : {} }));
const upload = (bytes: Uint8Array, cookie: string | null = owner()) =>
  L.vyp.POST(new Request("https://x.test/api/admin/podpiski/vypiska", { method: "POST", headers: { "content-type": "application/octet-stream", ...(cookie ? { cookie } : {}) }, body: bytes as unknown as BodyInit }));

async function partner(): Promise<string> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email, legal_name, inn, contract_no, contract_date) values (${id}, ${"Этажи " + id}, 'live', ${id + "@x.test"}, 'ООО «Этажи»', '7202106387', 'ЭТ-3/26', '2026-12-20')`;
  return id;
}
const FORM = (partnerId: string, extra: Record<string, unknown> = {}) => ({ action: "create", partnerId, qty: 100, day: 10, firstMonth: "2027-02", invoiceEmail: "buh@x.test", ...extra });

/** Выписка 1С в Windows-1251, как из клиент-банка. */
function statement(docs: { no: string; sum: string; purpose: string; inn?: string }[]): Uint8Array {
  const text = ["1CClientBankExchange", "ВерсияФормата=1.03", "Кодировка=Windows", "Отправитель=Банк", "СекцияРасчСчет", "РасчСчет=40802810000000000000", "КонецРасчСчет"]
    .concat(docs.flatMap((d) => ["СекцияДокумент=Платежное поручение", `Номер=${d.no}`, "Дата=15.02.2027", `Сумма=${d.sum}`, `ПлательщикИНН=${d.inn ?? "7202106387"}`, "Плательщик1=ООО Этажи", `ПолучательИНН=${OUR_INN}`, `НазначениеПлатежа=${d.purpose}`, "КонецДокумента"]))
    .concat(["КонецФайла"]).join("\r\n");
  const map = new Map<string, number>();
  const dec = new TextDecoder("windows-1251");
  for (let b = 0x80; b <= 0xff; b++) map.set(dec.decode(Uint8Array.of(b)), b);
  const out: number[] = [];
  for (const ch of text) out.push(ch.charCodeAt(0) < 0x80 ? ch.charCodeAt(0) : map.get(ch) ?? 0x3f);
  return Uint8Array.from(out);
}
const advance = async (id: string): Promise<number> => Number((await pg`select coalesce(sum(amount_kop), 0) as n from partner_advance where partner_id = ${id}`)[0]!.n);
const paidQty = async (id: string): Promise<number> => Number((await pg`select coalesce(sum(qty), 0) as n from partner_limit_ledger where partner_id = ${id} and kind = 'paid'`)[0]!.n);

describe.skipIf(!URL)("«Админ → Подписки» (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = KEY;
    process.env.PARTNER_API = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      route: await import("@/app/api/admin/podpiski/route"),
      vyp: await import("@/app/api/admin/podpiski/vypiska/route"),
      session: await import("@/lib/admin/session"),
      repo: await import("@/lib/subscription/repo"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_advance where partner_id like ${P + "%"}`;
    await pg`delete from partner_bank_payments where partner_id like ${P + "%"} or payer_inn in ('7202106387', '5000000000', '5000000001')`;
    await pg`delete from partner_sub_invoices where partner_id like ${P + "%"}`;
    await pg`delete from partner_subscription_changes where subscription_id in (select id from partner_subscriptions where partner_id like ${P + "%"})`;
    await pg`delete from partner_subscriptions where partner_id like ${P + "%"}`;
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

  it("без входа владельца — 404 на все ручки; чужой источник — 403; неизвестное действие — 400", async () => {
    const id = await partner();
    expect((await get(null)).status).toBe(404);
    expect((await post(FORM(id), null)).status).toBe(404);
    expect((await upload(statement([]), null)).status).toBe(404);
    expect((await post(FORM(id), owner(), { origin: "https://evil.example" })).status).toBe(403);
    expect((await post({ action: "что-то" })).status).toBe(400);
    expect((await pg`select 1 from partner_subscriptions where partner_id = ${id}`).length).toBe(0);
  });

  it("оформить по письму: подписка заведена и подтверждена, договор и ЭДО сохранены, обзор показывает её; повтор — отказ; кривая форма — 400", async () => {
    const id = await partner();
    const r = await post(FORM(id, { contractNo: "ЭТ-17", contractDate: "2027-01-12", edoOperator: "Диадок", edoId: "2AL-1" }));
    expect(r.status).toBe(200);
    expect(await r.json()).toMatchObject({ ok: true, firstInvoice: "2027-02-10", mailed: true });
    expect(mails.map((m) => m.to)).toEqual(["buh@x.test"]);
    const o = (await (await get()).json()) as { subs: { partnerId: string; qty: number; edo: string; contract: string; noContract: boolean; status: string; confirmed: boolean; code: string }[]; partners: { id: string }[] };
    const s = o.subs.find((x) => x.partnerId === id)!;
    expect(s).toMatchObject({ qty: 100, status: "active", confirmed: true, edo: "Диадок, 2AL-1", contract: "№ ЭТ-17 от 12 января 2027", code: `RL-${id}` });
    expect(s.noContract).toBe(false);
    await pg`update partners set contract_no = null, contract_date = null where id = ${id}`;   // номер сняли — в окне «Подписки» метка «договора нет» (Z179)
    const o2 = (await (await get()).json()) as { subs: { partnerId: string; noContract: boolean }[] };
    expect(o2.subs.find((x) => x.partnerId === id)!.noContract).toBe(true);
    await pg`update partners set contract_no = 'ЭТ-17', contract_date = '2027-01-12' where id = ${id}`;
    expect(o.partners.some((x) => x.id === id)).toBe(true);
    expect(((await (await post(FORM(id))).json()) as { error: string }).error).toBe("exists");
    for (const bad of [{ qty: 0 }, { day: 31 }, { invoiceEmail: "нет" }, { firstMonth: "2020-01" }, { contractDate: "2027-01-12" }]) {
      const b = await post(FORM(await partner(), bad));
      expect(b.status).toBe(400);
    }
  });

  it("изменить по письму и отменить: ответ называет, с какого счёта; без действующей подписки — 404", async () => {
    const id = await partner();
    expect((await post({ action: "change", partnerId: id, qty: 50 })).status).toBe(404);
    await post(FORM(id));
    const c = await post({ action: "change", partnerId: id, qty: 250, invoiceEmail: "new@x.test" });
    expect(c.status).toBe(200);
    expect(await c.json()).toMatchObject({ ok: true, effectiveDate: "2027-02-10" });
    const x = await post({ action: "change", partnerId: id, cancel: true });
    expect(x.status).toBe(200);
    expect((await post({ action: "change", partnerId: id, qty: 0 })).status).toBe(400);
  });

  it("выписка: оплата по номеру в назначении зачисляется; повторная загрузка не зачисляет второй раз; не 1С — 400; пустой — 400", async () => {
    const id = await partner();
    await post(FORM(id));
    await L.repo.runSubscriptions({ now: new Date("2027-02-10T12:00:00+03:00"), send: async () => true });
    const [inv] = await pg`select invoice_no, sum_kop::int as sum from partner_sub_invoices where partner_id = ${id}`;
    const file = statement([{ no: "501", sum: (Number(inv!.sum) / 100).toFixed(2), purpose: `Оплата по счёту № ${inv!.invoice_no} от 10.02.2027` }]);
    const r = await upload(file);
    expect(r.status).toBe(200);
    expect(await r.json()).toMatchObject({ ok: true, total: 1, matched: 1, unmatched: 0 });
    expect(await paidQty(id)).toBe(100);
    expect(await (await upload(file)).json()).toMatchObject({ duplicates: 1, matched: 0 });
    expect(await paidQty(id)).toBe(100);
    expect((await upload(new TextEncoder().encode("просто текст"))).status).toBe(400);
    expect((await upload(new Uint8Array(0))).status).toBe(400);
  });

  it("платёж без счёта: попадает в «разобрать»; админ зачисляет его к счёту, в аванс партнёру; аванс возвращается", async () => {
    const id = await partner();
    await post(FORM(id));
    await L.repo.runSubscriptions({ now: new Date("2027-02-10T12:00:00+03:00"), send: async () => true });
    const [inv] = await pg`select invoice_no, sum_kop::int as sum from partner_sub_invoices where partner_id = ${id}`;
    const rub = (k: number) => (k / 100).toFixed(2);
    const mid = Number(inv!.sum);
    await upload(statement([{ no: "601", sum: rub(mid), purpose: "за сервис", inn: "5000000000" }, { no: "602", sum: "700.00", purpose: "аванс", inn: "5000000001" }]));
    const o = (await (await get()).json()) as { payments: { id: number; docNo: string; status: string }[] };
    const p1 = o.payments.find((p) => p.docNo === "601")!;
    const p2 = o.payments.find((p) => p.docNo === "602")!;
    expect(p1.status).toBe("unmatched");
    const a = await post({ action: "assign", paymentId: p1.id, invoiceNo: inv!.invoice_no });
    expect(a.status).toBe(200);
    expect(await a.json()).toMatchObject({ ok: true, outcome: "matched" });
    expect(await paidQty(id)).toBe(100);
    expect((await post({ action: "assign", paymentId: p1.id, invoiceNo: inv!.invoice_no })).status).toBe(404);   // повторно тот же платёж не зачесть
    expect((await post({ action: "to-advance", paymentId: p2.id, partnerId: id })).status).toBe(200);
    expect(await advance(id)).toBe(70000);
    const rf = await post({ action: "refund", partnerId: id, amountRub: 200 });
    expect(await rf.json()).toMatchObject({ ok: true, refundedKop: 20000 });
    expect(await advance(id)).toBe(50000);
    expect(((await (await post({ action: "refund", partnerId: id, amountRub: 9999 })).json()) as { error: string }).error).toBe("bad_amount");
    expect(await (await post({ action: "refund", partnerId: id })).json()).toMatchObject({ refundedKop: 50000 });
    expect(((await (await post({ action: "refund", partnerId: id })).json()) as { error: string }).error).toBe("no_advance");
  });

  it("не хватило денег: платёж ждёт доплату; «наибольшее целое» зачисляет по ступени, остаток уходит в аванс", async () => {
    const id = await partner();
    await post(FORM(id, { qty: 250 }));
    await L.repo.runSubscriptions({ now: new Date("2027-02-10T12:00:00+03:00"), send: async () => true });
    const [inv] = await pg`select invoice_no from partner_sub_invoices where partner_id = ${id}`;
    await upload(statement([{ no: "701", sum: "19900.00", purpose: `по счёту № ${inv!.invoice_no}` }]));
    const o = (await (await get()).json()) as { payments: { status: string; invoiceNo: string }[]; subs: { partnerId: string; openInvoices: { paidKop: number }[] }[] };
    expect(o.payments.some((p) => p.status === "waiting" && p.invoiceNo === inv!.invoice_no)).toBe(true);
    expect(o.subs.find((s) => s.partnerId === id)!.openInvoices[0]!.paidKop).toBe(1990000);
    const r = await post({ action: "largest", invoiceNo: inv!.invoice_no });
    expect(await r.json()).toMatchObject({ ok: true, qty: 153, unit: 130, restKop: 1000 });
    expect(await paidQty(id)).toBe(153);
    expect(await advance(id)).toBe(1000);
    expect(((await (await post({ action: "largest", invoiceNo: inv!.invoice_no })).json()) as { error: string }).error).toBe("not_open");
  });
});
