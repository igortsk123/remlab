// «Пакет партнёра» (кадры 8б, 8в): новый размер пакета и новый партнёр. Всё в одной транзакции с блокировкой строки партнёра:
// двойной клик или два окна подряд дают одно пополнение (второй запрос видит уже новый размер и ничего не добавляет).
// Размер — новый ИТОГ пополненного; в журнал (`partner_limit_ledger`) идёт разница. Меньше уже выданного — отказ (журнал только растёт, ❓28).
// Остаток после = размер − использовано. Письмо при 15 % — прежним путём (`limit-mail.ts`): одно на пополнение, выключатель — `partners.low_mail`.

import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import { packPrice, topup } from "@/lib/partner-api/limit";
import { MAX_SIZE, packKind, type PackKind } from "@/lib/admin/partners-view";
import { closeRequestSql } from "@/lib/lk/limit";
import { normalizePhone } from "@/lib/lk/phone";

type Tx = Parameters<Parameters<ReturnType<typeof db>["transaction"]>[0]>[0];

const q = async <T>(ex: Pick<Tx, "execute">, s: SQL): Promise<T[]> => (await ex.execute(s)) as unknown as T[];

const TOTAL = (id: string) => sql`select coalesce(sum(qty) filter (where kind in ('test', 'paid')), 0)::int as total,
  coalesce(sum(qty), 0)::int as remaining from partner_limit_ledger where partner_id = ${id}`;

export type PackageOk = { ok: true; size: number; remaining: number; kind: PackKind; delta: number };
export type CreateOk = PackageOk & { id: string };
export type PackageError = "not_found" | "bad_size" | "below_issued" | "bad_name" | "bad_email" | "name_taken" | "bad_phone" | "phone_taken";
export type Fail = { ok: false; error: PackageError; issued?: number };

const audit = (action: string, partnerId: string, detail: Record<string, unknown>) =>
  sql`insert into admin_audit_log (action, partner_id, detail) values (${action}, ${partnerId}, ${JSON.stringify(detail)}::jsonb)`;

/** Поставить размер пакета существующему партнёру. */
export async function setPackage(partnerId: string, size: number, lowMail: boolean): Promise<PackageOk | Fail> {
  if (!Number.isInteger(size) || size < 1 || size > MAX_SIZE) return { ok: false, error: "bad_size" };
  return db().transaction(async (tx): Promise<PackageOk | Fail> => {
    const [p] = await q<{ mode: string }>(tx, sql`select mode from partners where id = ${partnerId} for update`);
    if (!p) return { ok: false, error: "not_found" };
    const [t] = await q<{ total: number }>(tx, TOTAL(partnerId));
    const issued = t!.total;
    const delta = size - issued;
    if (delta < 0) return { ok: false, error: "below_issued", issued };
    // Есть выставленный счёт (партнёр пополнял по месячной сетке) — это оплаченная покупка и по цене из счёта, каким бы малым ни был размер пакета.
    const [rq] = await q<{ unit_rub: number }>(tx, sql`select unit_rub from partner_topup_requests where partner_id = ${partnerId} and status = 'open'`);
    const kind: PackKind = rq && delta > 0 ? "paid" : packKind(size);
    if (delta > 0) await topup(partnerId, kind, delta, kind === "paid" ? (rq ? rq.unit_rub : packPrice(size)) : undefined, rq ? `по счёту, пакет до ${size}` : `пакет до ${size}`, tx);
    if (delta > 0) await tx.execute(closeRequestSql(partnerId));   // партнёр просил пополнить — админ пополнил: заявка закрыта
    // тест → боевой — только вверх, и только когда добавили платное; назад окно режим не возвращает
    await tx.execute(sql`update partners set low_mail = ${lowMail}, mode = case when ${kind === "paid" && delta > 0} then 'live' else mode end where id = ${partnerId}`);
    await tx.execute(audit("partner.package", partnerId, { size, issued, delta, kind, lowMail }));
    const [b] = await q<{ remaining: number }>(tx, TOTAL(partnerId));
    return { ok: true, size, remaining: b!.remaining, kind, delta };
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
export type CreateInput = { name: string; email: string; size: number; lowMail: boolean; phone?: string };

/** Новый партнёр: строка, первое пополнение (тест — до 100, платное — от 100). Почта не обязательна. */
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
  return db().transaction(async (tx): Promise<CreateOk | Fail> => {
    await tx.execute(sql`select pg_advisory_xact_lock(hashtext('admin.partners.create'))`);   // два «Добавить» подряд — по очереди
    // сравниваем в коде, не в SQL: lower() в базе с локалью C кириллицу не сворачивает; партнёров — единицы–сотни
    const same = (await q<{ name: string }>(tx, sql`select name from partners`)).some((r) => r.name.toLowerCase() === name.toLowerCase());
    if (same) return { ok: false, error: "name_taken" };
    if (phone && (await q<{ n: number }>(tx, sql`select (select count(*) from partners where phone = ${phone}) + (select count(*) from partner_staff where phone = ${phone}) as n`))[0]!.n > 0) return { ok: false, error: "phone_taken" };
    const base = slugify(name);
    let id = base;
    for (let i = 2; (await q<{ n: number }>(tx, sql`select count(*)::int as n from partners where id = ${id}`))[0]!.n > 0; i++) id = `${base}-${i}`;
    const kind = packKind(size);
    await tx.execute(sql`insert into partners (id, name, mode, email, low_mail, phone) values (${id}, ${name}, ${kind === "paid" ? "live" : "test"}, ${email || null}, ${input.lowMail}, ${phone})`);
    await topup(id, kind, size, kind === "paid" ? packPrice(size) : undefined, "первый пакет", tx);
    await tx.execute(audit("partner.create", id, { size, kind, lowMail: input.lowMail, hasEmail: !!email, hasPhone: !!phone }));
    return { ok: true, id, size, remaining: size, kind, delta: size };
  });
}
