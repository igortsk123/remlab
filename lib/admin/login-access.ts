// «Вход в кабинет» у партнёра (админ): телефон для входа, постоянный код, подключён ли Телеграм-бот.
// Телефон хранится у партнёра (`partners.phone`) и у его сотрудника-администратора (`partner_staff.phone`); меняется в одной транзакции.
// Постоянный код показывается один раз при выдаче; в базе — подпись, в журнале админа — только факт выдачи (без кода).

import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import { formatPhone, normalizePhone } from "@/lib/lk/phone";
import { issuePermanentCode, staffByPhone } from "@/lib/lk/login-code";
import { auditInsert } from "@/lib/admin/audit";

type Tx = Parameters<Parameters<ReturnType<typeof db>["transaction"]>[0]>[0];
const q = async <T>(ex: Pick<Tx, "execute">, s: SQL): Promise<T[]> => (await ex.execute(s)) as unknown as T[];

export type AccessInfo = { phone: string | null; tgBound: boolean; hasCode: boolean; codeAt: string | null };
export type AccessError = "not_found" | "bad_phone" | "phone_taken" | "no_phone" | "no_key";
export type AccessFail = { ok: false; error: AccessError };

const audit = (action: string, partnerId: string, detail: Record<string, unknown>, actor: string) => auditInsert(action, partnerId, detail, actor);

export async function accessInfo(partnerId: string): Promise<(AccessInfo & { ok: true }) | AccessFail> {
  const [p] = await q<{ phone: string | null; tg: boolean; has_code: boolean; code_at: string | null }>(db(), sql`
    select p.phone,
      (p.phone is not null and exists (select 1 from lk_tg_contacts c where c.phone = p.phone)) as tg,
      exists (select 1 from partner_staff s where s.partner_id = p.id and s.code_hash is not null and s.active) as has_code,
      (select to_char(max(s.code_set_at) at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') from partner_staff s where s.partner_id = p.id and s.code_hash is not null) as code_at
    from partners p where p.id = ${partnerId}`);
  if (!p) return { ok: false, error: "not_found" };
  return { ok: true, phone: p.phone ? formatPhone(p.phone) : null, tgBound: p.tg, hasCode: p.has_code, codeAt: p.code_at };
}

/** Поставить или сменить телефон входа. Пустой — убрать (вход этого телефона закрывается). */
export async function setAccessPhone(partnerId: string, raw: string, actor: string): Promise<{ ok: true } | AccessFail> {
  if (!actor) throw new Error("setAccessPhone: нужен actor — кто сделал");
  const text = raw.trim();
  const phone = text ? normalizePhone(text) : null;
  if (text && !phone) return { ok: false, error: "bad_phone" };
  return db().transaction(async (tx): Promise<{ ok: true } | AccessFail> => {
    const [p] = await q<{ phone: string | null }>(tx, sql`select phone from partners where id = ${partnerId} for update`);
    if (!p) return { ok: false, error: "not_found" };
    if (phone) {
      const [t] = await q<{ n: number }>(tx, sql`select (select count(*) from partners where phone = ${phone} and id <> ${partnerId})
        + (select count(*) from partner_staff where phone = ${phone} and partner_id <> ${partnerId}) as n`);
      if (t!.n > 0) return { ok: false, error: "phone_taken" };
    }
    await tx.execute(sql`update partners set phone = ${phone} where id = ${partnerId}`);
    if (p.phone) {
      // у сотрудника-администратора со старым телефоном — новый (постоянный код остаётся за человеком); нет нового — выключаем вход
      if (phone) await tx.execute(sql`update partner_staff set phone = ${phone} where partner_id = ${partnerId} and phone = ${p.phone}`);
      else await tx.execute(sql`update partner_staff set phone = null where partner_id = ${partnerId} and phone = ${p.phone}`);
    }
    await tx.execute(audit("partner.phone", partnerId, { set: !!phone }, actor));
    return { ok: true };
  });
}

/** Выдать постоянный код администратору партнёра (старый перестаёт работать). Код возвращается один раз. */
export async function issueAccessCode(partnerId: string, actor: string): Promise<{ ok: true; code: string } | AccessFail> {
  if (!actor) throw new Error("issueAccessCode: нужен actor — кто сделал");
  const [p] = await q<{ phone: string | null }>(db(), sql`select phone from partners where id = ${partnerId}`);
  if (!p) return { ok: false, error: "not_found" };
  if (!p.phone) return { ok: false, error: "no_phone" };
  const staff = await staffByPhone(p.phone);
  if (!staff || staff.partnerId !== partnerId) return { ok: false, error: "no_phone" };
  const code = await issuePermanentCode(staff.id);
  if (!code) return { ok: false, error: "no_key" };
  await db().execute(audit("partner.code", partnerId, { staffId: staff.id }, actor));
  return { ok: true, code };
}
