import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// «УПД к счёту» в «Админ → Счета» (Z139, ответ владельца 26.12) на НАСТОЯЩЕЙ Postgres: только вошедший владелец (404 без входа, 403 чужой Origin); только оплаченный счёт;
// не хватает реквизитов покупателя — файла нет и в журнал ничего не пишется; хватает — XML ФНС 5.03 (windows-1251) и PDF, строка в журнале выгрузок и в журнале действий,
// метка «выгружен» в списке счетов; покупатель — как в счёте (снимок), ОГРН и адрес — из «Компании»; плохие номер, дата, формат — отказ без записи.
// Гоняется только при TEST_DATABASE_URL, иначе пропускается. Файл XML сверяется со схемой ФНС отдельно (`tools/ops/upd_xsd_check.py`, образцы).

const URL = process.env.TEST_DATABASE_URL;
const KEY = "o".repeat(40);
const N = "УПД ";

type Lib = {
  route: typeof import("@/app/api/admin/scheta/[id]/upd/route");
  session: typeof import("@/lib/admin/session");
  nach: typeof import("@/lib/admin/nachisleniya");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;

const owner = () => `${L.session.ADMIN_COOKIE}=${L.session.signAdminToken(Date.now())!}`;
const ctx = (id: number | string) => ({ params: Promise.resolve({ id: String(id) }) });
const get = (id: number | string, cookie = owner()) => L.route.GET(new Request(`https://x.test/api/admin/scheta/${id}/upd`, { headers: cookie ? { cookie } : {} }), ctx(id));
const post = (id: number | string, body: unknown, cookie = owner(), origin?: string) =>
  L.route.POST(new Request(`https://x.test/api/admin/scheta/${id}/upd`, {
    method: "POST", headers: { "content-type": "application/json", ...(cookie ? { cookie } : {}), ...(origin ? { origin } : {}) }, body: JSON.stringify(body),
  }), ctx(id));
const journal = (id: number) => pg`select upd_no, to_char(upd_date, 'YYYY-MM-DD') as upd_date, format, file_name from partner_upd_exports where topup_id = ${id} order by id`;
const audit = (partnerId: string) => pg`select detail from admin_audit_log where partner_id = ${partnerId} and action = 'partner.upd' order by id`;
const shift = (iso: string, d: number) => new Date(new Date(`${iso}T00:00:00Z`).getTime() + d * 86_400_000).toISOString().slice(0, 10);

describe.skipIf(!URL)("админка: УПД к счёту (real postgres)", () => {
  let today = "";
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
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) {
        await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
      }
    });
    L = {
      route: await import("@/app/api/admin/scheta/[id]/upd/route"),
      session: await import("@/lib/admin/session"),
      nach: await import("@/lib/admin/nachisleniya"),
    };
    today = L.nach.todayMsk();
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    const ids = (await pg`select id from partners where name like ${N + "%"}`).map((r) => r.id as string);
    if (!ids.length) return;
    await pg`delete from partner_upd_exports where partner_id = any(${ids})`;
    await pg`delete from admin_audit_log where partner_id = any(${ids})`;
    await pg`delete from partner_topup_requests where partner_id = any(${ids})`;
    await pg`delete from partners where id = any(${ids})`;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  /** Партнёр + счёт: оплаченный (по умолчанию) или нет; реквизиты «Компании» — по желанию. */
  async function mk(id: string, o: { paid?: boolean; company?: boolean } = {}): Promise<number> {
    const paid = o.paid ?? true;
    await pg`insert into partners (id, name, mode, legal_name, inn, kpp, contract_no, contract_date) values (${id}, ${N + id}, 'live', ${"ООО «Партнёр " + id + "»"}, '7707083893', '770701001', 'РЛ-17', '2026-12-10')`;
    if (o.company) await pg`update partners set ogrn = '1027700132195', address = '107078, г. Москва, ул. Мясницкая, д. 35, оф. 4' where id = ${id}`;
    const buyer = pg.json({ name: "ООО «Счётное название»", inn: "7707083893", kpp: "770701001" });
    const [r] = await pg`insert into partner_topup_requests (partner_id, qty, unit_rub, sum_rub, status, invoice_no, invoice_date, buyer, topup_ledger_id, paid_on, pay_no, closed_at)
      values (${id}, 150, 120, 18000, ${paid ? "done" : "open"}, ${"U-" + id}, ${shift(today, -3)}::date, ${buyer}, ${paid ? 1 : null}, ${paid ? today : null}::date, ${paid ? "417" : null}, ${paid ? new Date() : null}) returning id`;
    return Number(r!.id);
  }

  it("без входа владельца и с чужой подписью — 404; чужой Origin — 403; в журнал ничего", async () => {
    const id = await mk("upd-a", { company: true });
    for (const c of ["", "lk_admin=1800000000000." + "0".repeat(64)]) {
      expect((await get(id, c)).status).toBe(404);
      expect((await post(id, { format: "xml" }, c)).status).toBe(404);
    }
    expect((await post(id, { format: "xml" }, owner(), "https://evil.test")).status).toBe(403);
    expect(await journal(id)).toHaveLength(0);
  });

  it("счёта нет или id не число — 404; счёт не оплачен — 409 not_paid", async () => {
    const id = await mk("upd-b", { paid: false, company: true });
    expect((await get(999999999)).status).toBe(404);
    expect((await get("abc")).status).toBe(404);
    expect((await post("abc", { format: "xml" })).status).toBe(404);
    expect((await get(id)).status).toBe(409);
    const r = await post(id, { format: "xml" });
    expect(r.status).toBe(409);
    expect((await r.json()).error).toBe("not_paid");
    expect(await journal(id)).toHaveLength(0);
  });

  it("у покупателя нет ОГРН и адреса — окно показывает, чего не хватает; скачать нельзя, в журнал ничего", async () => {
    const id = await mk("upd-c");
    const p = await (await get(id)).json();
    expect(p).toMatchObject({ ok: true, ready: false, missingSeller: [], nomer: "U-upd-c", data: today, minData: today, maxData: today });
    expect(p.missingBuyer).toEqual(["покупатель: ОГРН", "покупатель: адрес"]);
    for (const format of ["xml", "pdf"]) {
      const r = await post(id, { format });
      expect(r.status).toBe(409);
      expect(await r.json()).toEqual({ error: "not_ready", missing: ["покупатель: ОГРН", "покупатель: адрес"] });
    }
    expect(await journal(id)).toHaveLength(0);
    expect(await audit("upd-c")).toHaveLength(0);
  });

  it("реквизиты есть — XML ФНС 5.03 в windows-1251: покупатель как в счёте, ОГРН и адрес из «Компании», договор; запись в журнал и в действия; метка «выгружен»", async () => {
    const id = await mk("upd-d", { company: true });
    const p = await (await get(id)).json();
    expect(p).toMatchObject({ ready: true, missingBuyer: [], missingSeller: [], qty: 150, sum: 18000 });
    expect(p.line).toBe("Лицензионное вознаграждение, Пакет 150 шт. — 150 шт. × 120 ₽ = 18 000 ₽, без НДС");
    const r = await post(id, { format: "xml", nomer: "2/1", data: today });
    expect(r.status).toBe(200);
    expect(r.headers.get("content-type")).toBe("application/xml; charset=windows-1251");
    const disp = r.headers.get("content-disposition")!;
    expect(disp).toMatch(/^attachment; filename="ON_NSCHFDOPPR_7707083893_420221376189_\d{8}_[0-9A-F-]{36}\.xml"$/);
    const buf = Buffer.from(await r.arrayBuffer());
    const xml = new TextDecoder("windows-1251").decode(buf);
    if (process.env.UPD_DB_OUT) await fs.writeFile(process.env.UPD_DB_OUT, buf);
    expect(xml).toContain('encoding="windows-1251"');
    expect(xml).toContain('НомерДок="2/1"');
    expect(xml).toContain('Функция="ДОП"');
    expect(xml).toContain('НаимОрг="ООО «Счётное название»"'); // название из счёта, не из карточки
    expect(xml).toContain('ИННЮЛ="7707083893" КПП="770701001"');
    expect(xml).toContain('КодРегион="77"');
    expect(xml).toContain('КолТов="150"');
    expect(xml).toContain('СтТовБезНДС="18000.00"');
    expect(xml).toContain('<ОснПер РеквНаимДок="Договор" РеквНомерДок="РЛ-17" РеквДатаДок="10.12.2026"/>');
    expect(await journal(id)).toEqual([{ upd_no: "2/1", upd_date: today, format: "xml", file_name: disp.match(/filename="([^"]+)"/)![1] }]);
    expect((await audit("upd-d"))[0]!.detail).toMatchObject({ invoiceId: id, invoiceNo: "U-upd-d", updNo: "2/1", updDate: today, format: "xml" });
    const paid = (await L.nach.listInvoices("paid")).items.find((i) => i.id === id)!;
    expect(paid.updAt).not.toBeNull();
    expect((await (await get(id)).json()).history).toMatchObject([{ format: "xml", nomer: "2/1", date: today }]);
  });

  it("PDF: настоящий файл, имя из номера и даты; вторая выгрузка — вторая строка журнала; в списке счетов «не выгружен» до первой", async () => {
    const id = await mk("upd-e", { company: true });
    expect((await L.nach.listInvoices("paid")).items.find((i) => i.id === id)!.updAt).toBeNull();
    const r = await post(id, { format: "pdf" });
    expect(r.status).toBe(200);
    expect(r.headers.get("content-type")).toBe("application/pdf");
    expect(r.headers.get("content-disposition")).toBe(`attachment; filename="upd-U-upd-e-${today}.pdf"`);
    expect(Buffer.from(await r.arrayBuffer()).subarray(0, 5).toString()).toBe("%PDF-");
    await post(id, { format: "xml" });
    expect((await journal(id)).map((j) => j.format)).toEqual(["pdf", "xml"]);
  });

  it("номер с русскими буквами в PDF-имени — латиницей; плохой номер, дата, формат — отказ без записи", async () => {
    const id = await mk("upd-f", { company: true });
    const ok = await post(id, { format: "pdf", nomer: "УПД-5" });
    expect(ok.headers.get("content-disposition")).toBe(`attachment; filename="upd-___-5-${today}.pdf"`);
    const n0 = (await journal(id)).length;
    const bad: [unknown, string, number][] = [
      [{ format: "xml", nomer: "a b!" }, "bad_no", 400], [{ format: "xml", nomer: "" }, "bad_no", 400], [{ format: "xml", nomer: "x".repeat(41) }, "bad_no", 400],
      [{ format: "xml", data: shift(today, 1) }, "bad_date", 400], [{ format: "xml", data: shift(today, -1) }, "bad_date", 400], [{ format: "xml", data: "2026-02-30" }, "bad_date", 400],
      [{ format: "xml", data: "26.12.2026" }, "bad_date", 400], [{ format: "docx" }, "bad_format", 400], [{}, "bad_format", 400],
    ];
    for (const [body, error, status] of bad) {
      const r = await post(id, body);
      expect([r.status, (await r.json()).error], JSON.stringify(body)).toEqual([status, error]);
    }
    expect(await journal(id)).toHaveLength(n0);
  });

  it("дата УПД может быть в день оплаты и позже, но не раньше; сегодняшняя — предлагается сама", async () => {
    const id = await mk("upd-g", { company: true });
    await pg`update partner_topup_requests set paid_on = ${shift(today, -2)}::date where id = ${id}`;
    expect((await post(id, { format: "xml", data: shift(today, -2) })).status).toBe(200);
    expect((await post(id, { format: "xml", data: shift(today, -3) })).status).toBe(400);
    // несуществующий день внутри допустимого промежутка (между оплатой и сегодня) — отказ именно как «не дата», не как «раньше оплаты»
    const PY = String(Number(today.slice(0, 4)) - 1); // прошлый год: 1 января даты текущего года ещё «в будущем» (сервер отказывает 400)
    await pg`update partner_topup_requests set paid_on = ${PY + "-01-01"}::date where id = ${id}`;
    for (const d of [PY + "-02-30", PY + "-04-31", PY + "-06-00"]) expect((await post(id, { format: "xml", data: d })).status, d).toBe(400);
    expect((await post(id, { format: "xml", data: PY + "-02-28" })).status).toBe(200);
    expect((await (await get(id)).json())).toMatchObject({ data: today, minData: PY + "-01-01" });
  });

  it("ИП-покупатель без «ИП Фамилия Имя» в названии — отказ с подсказкой; ОГРНИП 15 цифр", async () => {
    const id = await mk("upd-h", { company: true });
    await pg`update partner_topup_requests set buyer = ${pg.json({ name: "ИП", inn: "540123456789" })} where id = ${id}`;
    await pg`update partners set ogrn = '1027700132195' where id = 'upd-h'`;
    const p = await (await get(id)).json();
    expect(p.missingBuyer).toEqual(["покупатель: ФИО предпринимателя в названии («ИП Фамилия Имя Отчество»)", "покупатель: ОГРНИП"]);
    expect((await post(id, { format: "xml" })).status).toBe(409);
  });
});
