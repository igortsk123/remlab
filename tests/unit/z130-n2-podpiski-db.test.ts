import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z130-n2 (директор 28.12): В3 — в журнале «Админ» (`admin_audit_log`) есть «кто сделал» у всех денежных действий «Подписок»:
// оформить, изменить, отменить, ручной зачёт платежа к счёту, платёж в аванс, «наибольшее целое», возврат аванса, выписка 1С (файл и каждый автозачёт);
// строка пишется в той же транзакции, что и действие (отказ действия — строки нет).
// В4 — выставление счёта подписки читает и списывает аванс под замком ПАРТНЁРА (как возврат аванса): возврат, начатый раньше, не даёт зачесть тот же аванс ещё раз.
// На НАСТОЯЩЕЙ Postgres, только при TEST_DATABASE_URL. Миграций нет (журнал и колонка `actor` — 089).

vi.mock("@/lib/leads/mailer", () => ({ sendLeadEmail: async () => true }));

const URL = process.env.TEST_DATABASE_URL;
const KEY = "o".repeat(40);
const P = "n2-";
const OUR_INN = "420221376189";
const PHONE = "+79005550177";
const at = (d: string, h = 12) => new Date(`${d}T${String(h).padStart(2, "0")}:00:00+03:00`);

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
let token = "";
let actor = "";

const cookie = () => `${L.session.ADMIN_COOKIE}=${token}`;
const post = (body: unknown) =>
  L.route.POST(new Request("https://x.test/api/admin/podpiski", { method: "POST", headers: { "content-type": "application/json", cookie: cookie() }, body: JSON.stringify(body) }));
const upload = (bytes: Uint8Array) =>
  L.vyp.POST(new Request("https://x.test/api/admin/podpiski/vypiska", { method: "POST", headers: { "content-type": "application/octet-stream", cookie: cookie() }, body: bytes as unknown as BodyInit }));

async function partner(): Promise<string> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email, legal_name, inn, contract_no, contract_date) values (${id}, ${"Этажи " + id}, 'live', ${id + "@x.test"}, 'ООО «Этажи»', '7202106387', 'ЭТ-1/26', '2026-12-20')`;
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
const journal = (id: string) => pg`select action, actor, detail from admin_audit_log where partner_id = ${id} order by id`;
const actions = async (id: string): Promise<string[]> => (await journal(id)).map((r) => r.action as string);

describe.skipIf(!URL)("Z130-n2: журнал «кто» у денежных действий Подписок и замок партнёра при выставлении счёта (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = KEY;
    process.env.PARTNER_API = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 3, onnotice: () => undefined });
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
    token = L.session.signAdminToken(Date.now(), process.env, PHONE)!;
    actor = L.session.adminActorOf(token, Date.now())!;
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    const own = pg`select id from partners where id like ${P + "%"}`;
    await pg`delete from admin_audit_log where partner_id like ${P + "%"} or actor = ${actor}`;
    await pg`delete from partner_advance where partner_id in (${own})`;
    await pg`delete from partner_bank_payments where partner_id in (${own}) or doc_no like 'N2-%'`;
    await pg`delete from partner_sub_invoices where partner_id in (${own})`;
    await pg`delete from partner_subscription_changes where subscription_id in (select id from partner_subscriptions where partner_id in (${own}))`;
    await pg`delete from partner_subscriptions where partner_id in (${own})`;
    await pg`delete from partner_limit_ledger where partner_id in (${own})`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("В3: оформить, изменить и отменить из Админа — строка с маской телефона; отказ (нет подписки, кривое число) — строки нет", async () => {
    const id = await partner();
    expect((await post({ action: "change", partnerId: id, qty: 50 })).status).toBe(404);
    expect((await post(FORM(id, { qty: 0 }))).status).toBe(400);
    expect(await actions(id)).toEqual([]);
    expect((await post(FORM(id))).status).toBe(200);
    expect((await post({ action: "change", partnerId: id, qty: 250 })).status).toBe(200);
    expect((await post({ action: "change", partnerId: id, cancel: true })).status).toBe(200);
    const j = await journal(id);
    expect(j.map((r) => r.action)).toEqual(["subscription.create", "subscription.change", "subscription.cancel"]);
    expect(new Set(j.map((r) => r.actor))).toEqual(new Set([actor]));
    expect(actor).toMatch(/\*\*\*/);                       // не телефон целиком, а маска
    expect(JSON.stringify(j)).not.toContain(PHONE);
    expect(j[0]!.detail).toMatchObject({ qty: 100, day: 10, firstMonth: "2027-02-01", source: "email" });
    expect(j[1]!.detail).toMatchObject({ qty: 250 });
  });

  it("В3: ручной зачёт к счёту, «наибольшее целое», платёж в аванс и возврат аванса — каждый оставляет строку с «кто» и суммами", async () => {
    const id = await partner();
    await post(FORM(id));
    await L.repo.runSubscriptions({ now: at("2027-02-10"), send: async () => true });
    const [inv] = await pg`select invoice_no, sum_kop::int as sum from partner_sub_invoices where partner_id = ${id}`;
    const no = inv!.invoice_no as string;
    // платёж меньше счёта на 1 ₽ и платёж на 700 ₽ — оба без номера счёта, «чужие» ИНН → «разобрать»
    const part = ((Number(inv!.sum) - 100) / 100).toFixed(2);
    expect((await upload(statement([{ no: "N2-1", sum: part, purpose: "за сервис", inn: "5000000000" }, { no: "N2-2", sum: "700.00", purpose: "аванс", inn: "5000000001" }]))).status).toBe(200);
    const [p1] = await pg`select id from partner_bank_payments where doc_no = 'N2-1'`;
    const [p2] = await pg`select id from partner_bank_payments where doc_no = 'N2-2'`;
    expect(await actions(id)).toEqual(["subscription.create"]);   // «разобрать» без хозяина: у платежей нет партнёра — строка только у файла

    expect((await post({ action: "assign", paymentId: Number(p1!.id), invoiceNo: no })).status).toBe(200);   // не хватает 1 ₽ → «ждём доплату»
    expect((await post({ action: "largest", invoiceNo: no })).status).toBe(200);
    expect((await post({ action: "to-advance", paymentId: Number(p2!.id), partnerId: id })).status).toBe(200);
    const before = await advance(id);
    expect((await post({ action: "refund", partnerId: id, amountRub: 200 })).status).toBe(200);
    expect(await advance(id)).toBe(before - 20000);

    const j = await journal(id);
    expect(j.map((r) => r.action)).toEqual(["subscription.create", "subscription.assign", "subscription.largest", "subscription.to_advance", "subscription.refund"]);
    expect(new Set(j.map((r) => r.actor))).toEqual(new Set([actor]));
    expect(j[1]!.detail).toMatchObject({ paymentId: Number(p1!.id), invoiceNo: no, outcome: "waiting", amountKop: Number(inv!.sum) - 100 });
    expect(j[2]!.detail).toMatchObject({ invoiceNo: no, paidKop: Number(inv!.sum) - 100 });
    expect(j[3]!.detail).toMatchObject({ paymentId: Number(p2!.id), amountKop: 70000 });
    expect(j[4]!.detail).toMatchObject({ refundedKop: 20000, balanceBeforeKop: before });
    // отказы строк не оставляют: тот же платёж второй раз, несуществующий счёт, возврат больше аванса
    expect((await post({ action: "assign", paymentId: Number(p1!.id), invoiceNo: no })).status).toBe(404);
    expect((await post({ action: "largest", invoiceNo: "нет-такого" })).status).toBe(404);
    expect((await post({ action: "to-advance", paymentId: Number(p2!.id), partnerId: id })).status).toBe(404);
    expect((await post({ action: "refund", partnerId: id, amountRub: 1e6 })).status).toBe(400);
    expect(await actions(id)).toHaveLength(5);
  });

  it("В3: выписка — одна строка на файл (без хозяина) с счётчиками и по строке на каждый автозачёт, в той же транзакции; повтор файла новых зачётов не пишет", async () => {
    const id = await partner();
    await post(FORM(id));
    await L.repo.runSubscriptions({ now: at("2027-02-10"), send: async () => true });
    const [inv] = await pg`select invoice_no, sum_kop::int as sum from partner_sub_invoices where partner_id = ${id}`;
    const file = statement([{ no: "N2-3", sum: (Number(inv!.sum) / 100).toFixed(2), purpose: `Оплата по счёту № ${inv!.invoice_no} от 10.02.2027` }]);
    expect((await upload(file)).status).toBe(200);
    const j = await journal(id);
    expect(j.map((r) => r.action)).toEqual(["subscription.create", "subscription.statement"]);
    expect(j[1]).toMatchObject({ actor });
    expect(j[1]!.detail).toMatchObject({ docNo: "N2-3", invoiceNo: inv!.invoice_no, how: "number", outcome: "matched", amountKop: Number(inv!.sum) });
    expect((await upload(file)).status).toBe(200);          // повтор: дубль, зачёта нет
    expect(await actions(id)).toEqual(["subscription.create", "subscription.statement"]);
    const files = await pg`select detail from admin_audit_log where action = 'subscription.statement.file' and actor = ${actor} order by id`;
    expect(files.map((r) => r.detail)).toEqual([
      { total: 1, duplicates: 0, matched: 1, waiting: 0, unmatched: 0, skipped: 0 },
      { total: 1, duplicates: 1, matched: 0, waiting: 0, unmatched: 0, skipped: 0 },
    ]);
  });

  it("В3: без cookie с телефоном (старая) запись всё равно не безымянная — actor из `ACTOR_UNKNOWN`", async () => {
    const id = await partner();
    const old = `${L.session.ADMIN_COOKIE}=${L.session.signAdminToken(Date.now())!}`;
    const r = await L.route.POST(new Request("https://x.test/api/admin/podpiski", { method: "POST", headers: { "content-type": "application/json", cookie: old }, body: JSON.stringify(FORM(id)) }));
    expect(r.status).toBe(200);
    expect((await journal(id)).map((x) => x.actor)).toEqual([L.session.ACTOR_UNKNOWN]);
  });

  it("В4: возврат аванса, уже державший партнёра, не даёт выставить счёт на тот же аванс — счёт ждёт замок и видит остаток после возврата", async () => {
    const id = await partner();
    const r = await L.repo.requestSubscription({ partnerId: id, qty: 100, day: 15, firstMonth: "2027-02", invoiceEmail: "buh@x.test", source: "admin", now: at("2027-01-20") });
    if (!r.ok) throw new Error(r.error);
    await L.repo.confirmSubscription(r.id, { now: at("2027-01-20"), send: async () => true });
    await pg`insert into partner_advance (partner_id, kind, amount_kop, note) values (${id}, 'in', 500000, 'тест')`;

    let unlock!: () => void;
    let locked!: () => void;
    const gotLock = new Promise<void>((res) => { locked = res; });
    const wait = new Promise<void>((res) => { unlock = res; });
    // «возврат аванса» в разгаре: замок партнёра взят, аванс ещё не снят
    const holder = pg.begin(async (tx) => {
      await tx`select 1 from partners where id = ${id} for update`;
      locked();
      await wait;
      await tx`insert into partner_advance (partner_id, kind, amount_kop, note) values (${id}, 'refund', -500000, 'возврат в разгаре')`;
    });
    await gotLock;
    const run = L.repo.runSubscriptions({ now: at("2027-02-15"), send: async () => true });
    const early = await Promise.race([run.then(() => "done"), new Promise<string>((res) => setTimeout(() => res("blocked"), 800))]);
    expect(early).toBe("blocked");                        // счёт ждёт, а не читает аванс мимо замка
    unlock();
    await holder;
    expect(await run).toMatchObject({ issued: 1 });
    const [inv] = await pg`select gross_kop::int as gross, advance_kop::int as adv, sum_kop::int as sum from partner_sub_invoices where partner_id = ${id}`;
    expect(inv).toMatchObject({ adv: 0, sum: Number(inv!.gross) });   // аванс уже возвращён — в счёт не зачтён
    expect(await advance(id)).toBe(0);                                // и в минус не ушёл
  });

  it("В4: без гонки аванс по-прежнему зачитывается в счёт, остаток в нуль", async () => {
    const id = await partner();
    const r = await L.repo.requestSubscription({ partnerId: id, qty: 100, day: 15, firstMonth: "2027-02", invoiceEmail: "buh@x.test", source: "admin", now: at("2027-01-20") });
    if (!r.ok) throw new Error(r.error);
    await L.repo.confirmSubscription(r.id, { now: at("2027-01-20"), send: async () => true });
    await pg`insert into partner_advance (partner_id, kind, amount_kop, note) values (${id}, 'in', 500000, 'тест')`;
    await L.repo.runSubscriptions({ now: at("2027-02-15"), send: async () => true });
    const [inv] = await pg`select gross_kop::int as gross, advance_kop::int as adv, sum_kop::int as sum from partner_sub_invoices where partner_id = ${id}`;
    expect(inv).toMatchObject({ adv: 500000, sum: Number(inv!.gross) - 500000 });
    expect(await advance(id)).toBe(0);
  });

  it("М2: два одновременных запуска суточного таймера — письмо со счётом уходит один раз, отметка стоит; упавшая отправка отметки не ставит и повторится", async () => {
    const id = await partner();
    const r = await L.repo.requestSubscription({ partnerId: id, qty: 100, day: 15, firstMonth: "2027-02", invoiceEmail: `${id}@buh.test`, source: "admin", now: at("2027-01-20") });
    if (!r.ok) throw new Error(r.error);
    await L.repo.confirmSubscription(r.id, { now: at("2027-01-20"), send: async () => true });
    const sent: string[] = [];
    const slow = async (to: string) => { sent.push(to); await new Promise((res) => setTimeout(res, 300)); return true; };
    const [a, b] = await Promise.all([L.repo.runSubscriptions({ now: at("2027-02-15"), send: slow }), L.repo.runSubscriptions({ now: at("2027-02-15"), send: slow })]);
    expect(sent.filter((to) => to === `${id}@buh.test`)).toHaveLength(1);
    expect(a.mailed + b.mailed).toBe(1);
    expect(a.issued + b.issued).toBe(1);                                  // и счёт один
    expect((await pg`select mailed_at from partner_sub_invoices where partner_id = ${id}`)[0]!.mailed_at).not.toBeNull();
    // сбой отправки: отметки нет, следующий запуск (в пределах 3 суток) пробует снова
    await pg`update partner_sub_invoices set mailed_at = null where partner_id = ${id}`;
    expect(await L.repo.runSubscriptions({ now: at("2027-02-16"), send: async () => false })).toMatchObject({ mailed: 0, mailFailed: 1 });
    expect((await pg`select mailed_at from partner_sub_invoices where partner_id = ${id}`)[0]!.mailed_at).toBeNull();
    expect(await L.repo.runSubscriptions({ now: at("2027-02-17"), send: async () => true })).toMatchObject({ mailed: 1, mailFailed: 0 });
  });
});
