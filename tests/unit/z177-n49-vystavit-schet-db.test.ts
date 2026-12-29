import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z177-n49: «Админ → Счета → Выставить счёт» на НАСТОЯЩЕЙ Postgres (TEST_DATABASE_URL), ручки `POST/GET /api/admin/scheta/issue` и `GET /api/admin/scheta/<id>/pdf`.
// Деньги: выставил админ → счёт в «Ждут оплаты» с пометкой «выставил администратор», PDF скачивается, номер следующий по порядку, повтор (двойной клик) — тот же счёт,
// без договора — отказ без номера из очереди, нет партнёра — 404, сессия кабинета (admin/accountant/agent) и без входа — 404 (как все ручки «Админ»), чужой Origin — 403;
// прежний открытый счёт закрывается; ledger не меняется до «Оплачен»; «Оплачен» работает на счёт админа; письма в служебный бот при выставлении админом нет.

const tg = vi.hoisted(() => ({ sent: [] as string[] }));
vi.mock("@/lib/leads/tg", () => ({ ADMIN_TG_TOKEN: () => "t", ADMIN_TG_CHAT: () => "1", tgSend: async (_t: string, _c: string, text: string) => { tg.sent.push(text); return { message_id: 1 }; } }));

const URL = process.env.TEST_DATABASE_URL;
const KEY = "o".repeat(40);
const P = "vyst49-";
const BUYER = { name: "ИП Шубина Ю. А.", inn: "420221376189" };

type Lib = {
  issue: typeof import("@/app/api/admin/scheta/issue/route");
  pdf: typeof import("@/app/api/admin/scheta/[id]/pdf/route");
  session: typeof import("@/lib/admin/session");
  lk: typeof import("@/lib/lk/session");
  limit: typeof import("@/lib/lk/limit");
  nach: typeof import("@/lib/admin/nachisleniya");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;

const owner = () => `${L.session.ADMIN_COOKIE}=${L.session.signAdminToken(Date.now())!}`;
const post = (body: unknown, cookie: string | null = owner(), origin?: string) =>
  L.issue.POST(new Request("https://x.test/api/admin/scheta/issue", {
    method: "POST", headers: { "content-type": "application/json", ...(cookie ? { cookie } : {}), ...(origin ? { origin } : {}) }, body: JSON.stringify(body),
  }));
const options = (cookie: string | null = owner()) => L.issue.GET(new Request("https://x.test/api/admin/scheta/issue", { headers: cookie ? { cookie } : {} }));
const pdf = (id: number | string, cookie: string | null = owner()) =>
  L.pdf.GET(new Request(`https://x.test/api/admin/scheta/${id}/pdf`, { headers: cookie ? { cookie } : {} }), { params: Promise.resolve({ id: String(id) }) });

async function make(contractNo: string | null, contractDate: string | null = null): Promise<string> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email, contract_no, contract_date) values (${id}, ${"Счёт49 " + n}, 'live', ${`${id}@vyst49-test.example`}, ${contractNo}, ${contractDate})`;
  await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${id}, 'paid', 10, 130)`;
  for (const role of ["admin", "accountant", "agent"]) await pg`insert into partner_staff (partner_id, email, role) values (${id}, ${`${role}.${id}@vyst49-test.example`}, ${role})`;
  return id;
}
const lkCookie = async (id: string, role: string) => {
  const [s] = await pg`select id from partner_staff where partner_id = ${id} and role = ${role}`;
  return `${L.lk.LK_COOKIE}=${L.lk.signLkToken(Number(s!.id), Date.now())!}`;
};
// Сколько номеров выдано: у свежей очереди last_value = 1 и is_called = false (ещё ни одного)
const seqLast = async () => Number((await pg`select (case when is_called then last_value else last_value - 1 end)::int as last from partner_invoice_seq`)[0]!.last);
const ledger = async (id: string) => (await pg`select count(*)::int as n, coalesce(sum(qty), 0)::int as s from partner_limit_ledger where partner_id = ${id}`)[0] as unknown as { n: number; s: number };
const topups = (id: string) => pg`select id::int as id, status, staff_id, invoice_no from partner_topup_requests where partner_id = ${id} order by id`;
const body = (partnerId: string, qty = 100, b: Record<string, unknown> = BUYER) => ({ partnerId, qty, ...b });

describe.skipIf(!URL)("Z177-n49: «Выставить счёт» в «Админ → Счета» (real postgres)", () => {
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
      issue: await import("@/app/api/admin/scheta/issue/route"),
      pdf: await import("@/app/api/admin/scheta/[id]/pdf/route"),
      session: await import("@/lib/admin/session"),
      lk: await import("@/lib/lk/session"),
      limit: await import("@/lib/lk/limit"),
      nach: await import("@/lib/admin/nachisleniya"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_topup_requests where partner_id like ${P + "%"}`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from admin_audit_log where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
    await pg`delete from rate_limits where key like ${"admin-topup:" + P + "%"}`.catch(() => undefined);
    tg.sent.length = 0;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("выставил админ: счёт в «Ждут оплаты», «выставил администратор», номер следующий по порядку, PDF скачивается; ledger не меняется; в журнал — partner.invoice; бот молчит", async () => {
    const id = await make("12", "2026-12-25");
    const before = await ledger(id);
    const last = await seqLast();
    const r = await post(body(id, 100));
    expect(r.status).toBe(200);
    const j = (await r.json()) as { ok: boolean; id: number; nomer: string; qty: number; unit: number; sum: number; replayed?: boolean };
    expect(j).toMatchObject({ ok: true, qty: 100, unit: 130, sum: 13000 });
    expect(j.replayed).toBeUndefined();
    expect(await seqLast()).toBe(last + 1);   // номер — следующий из ОДНОЙ очереди, без пропуска
    const rows = await topups(id);
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ status: "open", staff_id: null, invoice_no: j.nomer });
    expect(await ledger(id)).toEqual(before);   // до «Оплачен» планировок не прибавилось
    const list = await L.nach.listInvoices("open");
    expect(list.items.find((i) => i.id === j.id)).toMatchObject({ state: "open", byAdmin: true, nomer: j.nomer, sum: 13000 });
    const a = await pg`select action, actor, detail from admin_audit_log where partner_id = ${id} and action = 'partner.invoice'`;
    expect(a).toHaveLength(1);
    expect(a[0]!.actor).toBeTruthy();
    expect((a[0]!.detail as { invoiceNo: string; qty: number; sum: number })).toMatchObject({ invoiceNo: j.nomer, qty: 100, sum: 13000 });
    const f = await pdf(j.id);
    expect(f.status).toBe(200);
    expect(f.headers.get("content-type")).toBe("application/pdf");
    expect(Buffer.from(await f.arrayBuffer()).subarray(0, 5).toString()).toBe("%PDF-");
    expect(tg.sent).toEqual([]);   // администратор выставил сам — письма в служебный бот нет
  });

  it("повтор (двойной клик) — тот же счёт, номер из очереди не взят второй раз; потом другое число — новый счёт, прежний открытый закрыт", async () => {
    const id = await make("12");
    const first = (await (await post(body(id, 100))).json()) as { id: number; nomer: string };
    const last = await seqLast();
    const again = (await (await post(body(id, 100))).json()) as { id: number; nomer: string; replayed?: boolean };
    expect(again).toMatchObject({ id: first.id, nomer: first.nomer, replayed: true });
    expect(await seqLast()).toBe(last);
    expect(await topups(id)).toHaveLength(1);
    const opt = (await (await options()).json()) as { partners: { id: string; openNo: string | null; dogovor: string | null }[] };
    expect(opt.partners.find((p) => p.id === id)).toMatchObject({ openNo: first.nomer, dogovor: "Договор № 12" });   // окно предупредит «новый заменит его»
    const second = (await (await post(body(id, 250))).json()) as { id: number; nomer: string };
    expect(second.id).not.toBe(first.id);
    expect(await seqLast()).toBe(last + 1);
    expect((await topups(id)).map((x) => x.status)).toEqual(["cancelled", "open"]);
  });

  it("без договора — 409 no_contract: счёта нет, номер из очереди не взят, данные покупателя не записаны", async () => {
    const id = await make(null);
    const last = await seqLast();
    const r = await post(body(id));
    expect(r.status).toBe(409);
    expect(await r.json()).toEqual({ error: "no_contract" });
    expect(await seqLast()).toBe(last);
    expect(await topups(id)).toHaveLength(0);
    expect((await pg`select legal_name from partners where id = ${id}`)[0]!.legal_name).toBeNull();
    const opt = (await (await options()).json()) as { partners: { id: string; dogovor: string | null }[] };
    expect(opt.partners.find((p) => p.id === id)!.dogovor).toBeNull();
  });

  it("нет такого партнёра — 404 not_found; кривые данные — 400 без счёта", async () => {
    const last = await seqLast();
    const r = await post(body(`${P}net-takogo`));
    expect(r.status).toBe(404);
    expect(await r.json()).toEqual({ error: "not_found" });
    const id = await make("12");
    for (const [b, err] of [[{ qty: 100, ...BUYER }, "bad_partner"], [body(id, 0), "bad_qty"], [body(id, 1.5), "bad_qty"], [body(id, 100, { name: "И", inn: BUYER.inn }), "bad_name"], [body(id, 100, { name: BUYER.name, inn: "123" }), "bad_inn"]] as const) {
      const x = await post(b);
      expect(x.status).toBe(400);
      expect(((await x.json()) as { error: string }).error).toBe(err);
    }
    expect(await seqLast()).toBe(last);
    expect(await topups(id)).toHaveLength(0);
  });

  it("не владелец: без входа и с сессией кабинета (админ, бухгалтер, агент) — 404 и счёта нет; чужой Origin — 403", async () => {
    const id = await make("12");
    expect((await post(body(id), null)).status).toBe(404);
    expect((await options(null)).status).toBe(404);
    for (const role of ["admin", "accountant", "agent"]) {
      const c = await lkCookie(id, role);
      expect((await post(body(id), c)).status).toBe(404);
      expect((await options(c)).status).toBe(404);
    }
    expect((await post(body(id), owner(), "https://evil.example")).status).toBe(403);
    expect(await topups(id)).toHaveLength(0);
    const x = (await (await post(body(id))).json()) as { id: number };
    expect((await pdf(x.id, null)).status).toBe(404);
    expect((await pdf(x.id, await lkCookie(id, "admin"))).status).toBe(404);
    expect((await pdf(999999999)).status).toBe(404);
    expect((await pdf("abc")).status).toBe(404);
  });

  it("«Оплачен» на счёт админа — как на любой: +100 в ledger, счёт оплачен", async () => {
    const id = await make("12");
    const x = (await (await post(body(id, 100))).json()) as { id: number; nomer: string };
    const before = await ledger(id);
    const paid = await L.nach.markPaid(id, x.id, L.nach.todayMsk(), "П-49", "тест");
    expect(paid).toMatchObject({ ok: true, qty: 100, invoiceNo: x.nomer });
    const after = await ledger(id);
    expect(after).toEqual({ n: before.n + 1, s: before.s + 100 });
    expect((await L.nach.listInvoices("paid")).items.find((i) => i.id === x.id)).toMatchObject({ state: "paid", byAdmin: true });
  });

  it("«Пополнить» у партнёра — то же ядро: staff_id сотрудника, письмо в бот есть, byAdmin false", async () => {
    const id = await make("12");
    const [s] = await pg`select id from partner_staff where partner_id = ${id} and role = 'admin'`;
    const r = await L.limit.requestTopup(id, Number(s!.id), 100, BUYER);
    expect(r).toMatchObject({ ok: true, qty: 100, unit: 130, sum: 13000 });
    expect((await topups(id))[0]!.staff_id).not.toBeNull();
    expect(tg.sent).toHaveLength(1);
    expect((await L.nach.listInvoices("open")).items.find((i) => i.partnerId === id)!.byAdmin).toBe(false);
  });
});
