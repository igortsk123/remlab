// «Пакет партнёра» (кадры 8б, 8в): новый размер пакета и новый партнёр. Всё в одной транзакции с блокировкой строки партнёра:
// двойной клик или два окна подряд дают одно пополнение (второй запрос видит уже новый размер и ничего не добавляет).
// Размер — новый ИТОГ пополненного; в журнал (`partner_limit_ledger`) идёт разница. Меньше уже выданного — отказ (журнал только растёт, ❓28).
// Остаток после = размер − использовано. Письмо при 15 % — прежним путём (`limit-mail.ts`): одно на пополнение, выключатель — `partners.low_mail`.

import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import { TOPUP_KINDS, packPrice, topup } from "@/lib/partner-api/limit";
import { MAX_SIZE, isVid, type Vid } from "@/lib/admin/partners-view";
import { normalizePhone } from "@/lib/lk/phone";

type Tx = Parameters<Parameters<ReturnType<typeof db>["transaction"]>[0]>[0];

const q = async <T>(ex: Pick<Tx, "execute">, s: SQL): Promise<T[]> => (await ex.execute(s)) as unknown as T[];

const TOTAL = (id: string) => sql`select coalesce(sum(qty) filter (where kind in ${TOPUP_KINDS}), 0)::int as total,
  coalesce(sum(qty), 0)::int as remaining from partner_limit_ledger where partner_id = ${id}`;

export type PackageOk = { ok: true; size: number; remaining: number; kind: Vid; delta: number };
export type CreateOk = PackageOk & { id: string };
export type PackageError = "not_found" | "bad_size" | "below_issued" | "bad_name" | "bad_email" | "name_taken" | "bad_phone" | "phone_taken"
  | "bad_vid" | "bad_contract" | "invoice_not_found" | "invoice_used" | "invoice_qty" | "bad_cap";
export type Fail = { ok: false; error: PackageError; issued?: number; expected?: number };

/** Что админ выбрал в окне «Пакет»: вид пополнения (обязателен, когда размер растёт), счёт из кабинета партнёра, договор партнёра («Основание» в счёте). */
export type PackageChoice = { vid?: unknown; invoiceId?: unknown; contractNo?: unknown; contractDate?: unknown };

/** Договор: номер — до 40 знаков, дата — ГГГГ-ММ-ДД (настоящий день); оба пусты — договор не указан (в счёте строки «Основание» нет). Не задан вовсе (`undefined`) — не менять. */
function contractOf(c: PackageChoice): { no: string | null; date: string | null } | "bad" | null {
  if (c.contractNo === undefined && c.contractDate === undefined) return null;
  const no = typeof c.contractNo === "string" ? c.contractNo.replace(/\s+/g, " ").trim() : "";
  const date = typeof c.contractDate === "string" ? c.contractDate.trim() : "";
  if (no.length > 40) return "bad";
  if (date && (!/^\d{4}-\d{2}-\d{2}$/.test(date) || new Date(`${date}T00:00:00Z`).toISOString().slice(0, 10) !== date)) return "bad";
  return { no: no || null, date: no ? date || null : null };
}

const audit = (action: string, partnerId: string, detail: Record<string, unknown>) =>
  sql`insert into admin_audit_log (action, partner_id, detail) values (${action}, ${partnerId}, ${JSON.stringify(detail)}::jsonb)`;

/** Поставить размер пакета существующему партнёру. */
/** `dailyCap`: число — суточный потолок приёма (дыра 6), `null` — по умолчанию (десятая часть пакета, не меньше 20), не задано — без изменений. */
export async function setPackage(partnerId: string, size: number, lowMail: boolean, choice: PackageChoice = {}, dailyCap?: number | null): Promise<PackageOk | Fail> {
  if (!Number.isInteger(size) || size < 1 || size > MAX_SIZE) return { ok: false, error: "bad_size" };
  const contract = contractOf(choice);
  if (contract === "bad") return { ok: false, error: "bad_contract" };
  if (dailyCap != null && (!Number.isInteger(dailyCap) || dailyCap < 1 || dailyCap > MAX_SIZE)) return { ok: false, error: "bad_cap" };
  return db().transaction(async (tx): Promise<PackageOk | Fail> => {
    const [p] = await q<{ mode: string }>(tx, sql`select mode from partners where id = ${partnerId} for update`);
    if (!p) return { ok: false, error: "not_found" };
    const [t] = await q<{ total: number }>(tx, TOTAL(partnerId));
    const issued = t!.total;
    const delta = size - issued;
    if (delta < 0) return { ok: false, error: "below_issued", issued };
    // Вид пополнения — выбор админа, не размер пакета. Размер не растёт — вид не нужен (меняется только письмо и договор).
    let vid: Vid = "test";
    let invoice: { id: number; no: string; qty: number; unit: number } | null = null;
    if (delta > 0) {
      if (!isVid(choice.vid)) return { ok: false, error: "bad_vid" };
      vid = choice.vid;
      if (vid === "paid" && choice.invoiceId !== undefined && choice.invoiceId !== null) {
        // Зачислить можно любой счёт этого партнёра, в том числе отменённый (партнёр оплатил то, что новый счёт «снял»); дважды один счёт — нельзя
        const [r] = await q<{ id: string; invoice_no: string; qty: number; unit_rub: number; topup_ledger_id: string | null }>(tx, sql`
          select id, invoice_no, qty, unit_rub, topup_ledger_id from partner_topup_requests
          where id = ${typeof choice.invoiceId === "number" && Number.isSafeInteger(choice.invoiceId) ? choice.invoiceId : -1} and partner_id = ${partnerId} for update`);
        if (!r) return { ok: false, error: "invoice_not_found" };
        if (r.topup_ledger_id !== null) return { ok: false, error: "invoice_used" };
        if (r.qty !== delta) return { ok: false, error: "invoice_qty", expected: r.qty };
        invoice = { id: Number(r.id), no: r.invoice_no, qty: r.qty, unit: r.unit_rub };
      }
      // Цена платного — по объёму ЭТОГО пакета (delta), а не по итогу и не по месяцу; из счёта — цена счёта. Тест и компенсация цены не имеют.
      const note = vid === "comp" ? `компенсация по претензии, +${delta}` : vid === "test" ? `тест, +${delta}` : invoice ? `по счёту № ${invoice.no}, +${delta}` : `оплачено, +${delta}`;
      await topup(partnerId, vid, delta, vid === "paid" ? (invoice ? invoice.unit : packPrice(delta)) : undefined, note, tx);
      if (invoice) {
        const [l] = await q<{ id: string }>(tx, sql`select max(id)::text as id from partner_limit_ledger where partner_id = ${partnerId} and kind in ${TOPUP_KINDS}`);
        await tx.execute(sql`update partner_topup_requests set status = 'done', closed_at = coalesce(closed_at, now()), topup_ledger_id = ${l!.id}::bigint where id = ${invoice.id}`);
      }
    }
    // тест → боевой — только вверх, и только когда добавили платное; назад окно режим не возвращает
    await tx.execute(sql`update partners set low_mail = ${lowMail}, daily_cap = case when ${dailyCap === undefined} then daily_cap else ${dailyCap ?? null}::int end, mode = case when ${vid === "paid" && delta > 0} then 'live' else mode end where id = ${partnerId}`);
    if (contract) await tx.execute(sql`update partners set contract_no = ${contract.no}, contract_date = ${contract.date}::date where id = ${partnerId}`);
    await tx.execute(audit("partner.package", partnerId, { size, issued, delta, kind: vid, lowMail, ...(invoice ? { invoiceId: invoice.id } : {}), ...(contract ? { contractNo: contract.no, contractDate: contract.date } : {}), ...(dailyCap !== undefined ? { dailyCap } : {}) }));
    const [b] = await q<{ remaining: number }>(tx, TOTAL(partnerId));
    return { ok: true, size, remaining: b!.remaining, kind: vid, delta };
  });
}

const RU: Record<string, string> = {
  а: "a", б: "b", в: "v", г: "g", д: "d", е: "e", ё: "e", ж: "zh", з: "z", и: "i", й: "y", к: "k", л: "l", м: "m", н: "n", о: "o", п: "p",
  р: "r", с: "s", т: "t", у: "u", ф: "f", х: "h", ц: "c", ч: "ch", ш: "sh", щ: "sch", ъ: "", ы: "y", ь: "", э: "e", ю: "yu", я: "ya",
};

/** Код партнёра из названия: латиница, цифры, дефис; 2–34 знака (запас под «-2»). Совпало с чужим — суффикс подбирает `createPartner`. */
export function slugify(name: string): string {
  const s = [...name.toLowerCase()].map((c) => RU[c] ?? c).join("").replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 34).replace(/-+$/g, "");
  return s.length >= 2 ? s : "partner";
}

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/** `phone` — телефон для входа администратора кабинета (необязателен: партнёра можно добавить и без него, телефон ставится позже в окне «Вход»). */
export type CreateInput = { name: string; email: string; size: number; lowMail: boolean; phone?: string; vid?: unknown };

/** Новый партнёр: строка и первое пополнение; вид (оплачено / тест / компенсация) выбирает админ, по размеру не угадываем. Почта не обязательна. */
export async function createPartner(input: CreateInput): Promise<CreateOk | Fail> {
  const name = input.name.replace(/\s+/g, " ").trim();
  const email = input.email.trim();
  if (name.length < 2 || name.length > 80) return { ok: false, error: "bad_name" };
  if (email && (email.length > 120 || !EMAIL.test(email))) return { ok: false, error: "bad_email" };
  const phoneText = (input.phone ?? "").trim();
  const phone = phoneText ? normalizePhone(phoneText) : null;
  if (phoneText && !phone) return { ok: false, error: "bad_phone" };
  const size = input.size;
  if (!Number.isInteger(size) || size < 1 || size > MAX_SIZE) return { ok: false, error: "bad_size" };
  if (!isVid(input.vid)) return { ok: false, error: "bad_vid" };
  const vid: Vid = input.vid;
  return db().transaction(async (tx): Promise<CreateOk | Fail> => {
    await tx.execute(sql`select pg_advisory_xact_lock(hashtext('admin.partners.create'))`);   // два «Добавить» подряд — по очереди
    // сравниваем в коде, не в SQL: lower() в базе с локалью C кириллицу не сворачивает; партнёров — единицы–сотни
    const same = (await q<{ name: string }>(tx, sql`select name from partners`)).some((r) => r.name.toLowerCase() === name.toLowerCase());
    if (same) return { ok: false, error: "name_taken" };
    if (phone && (await q<{ n: number }>(tx, sql`select (select count(*) from partners where phone = ${phone}) + (select count(*) from partner_staff where phone = ${phone}) as n`))[0]!.n > 0) return { ok: false, error: "phone_taken" };
    const base = slugify(name);
    let id = base;
    for (let i = 2; (await q<{ n: number }>(tx, sql`select count(*)::int as n from partners where id = ${id}`))[0]!.n > 0; i++) id = `${base}-${i}`;
    await tx.execute(sql`insert into partners (id, name, mode, email, low_mail, phone) values (${id}, ${name}, ${vid === "paid" ? "live" : "test"}, ${email || null}, ${input.lowMail}, ${phone})`);
    await topup(id, vid, size, vid === "paid" ? packPrice(size) : undefined, "первый пакет", tx);
    await tx.execute(audit("partner.create", id, { size, kind: vid, lowMail: input.lowMail, hasEmail: !!email, hasPhone: !!phone }));
    return { ok: true, id, size, remaining: size, kind: vid, delta: size };
  });
}
