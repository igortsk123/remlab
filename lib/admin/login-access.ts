// «Вход в кабинет» у партнёра (админ): телефон для входа, постоянный код, подключён ли Телеграм-бот.
// Телефон хранится у партнёра (`partners.phone`) и у его сотрудника-администратора (`partner_staff.phone`); меняется в одной транзакции.
// Постоянный код показывается один раз при выдаче; в базе — подпись, в журнале админа — только факт выдачи (без кода).

import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import { formatPhone, normalizePhone } from "@/lib/lk/phone";
import { issuePermanentCode, staffByPhone } from "@/lib/lk/login-code";
import { issuePermanentCodeFor, revokePermanentCode } from "@/lib/access/staff";
import { ROLE_LABEL, isRole, type StaffRole } from "@/lib/lk/company-view";
import { auditInsert } from "@/lib/admin/audit";

type Tx = Parameters<Parameters<ReturnType<typeof db>["transaction"]>[0]>[0];
const q = async <T>(ex: Pick<Tx, "execute">, s: SQL): Promise<T[]> => (await ex.execute(s)) as unknown as T[];

/** Сотрудник компании в окне «Вход в кабинет» (Z177): у кого есть постоянный код и с какого числа; код — одному, любому сотруднику (решение директора). */
export type AccessStaff = { id: number; name: string | null; phone: string | null; role: StaffRole; roleLabel: string; active: boolean; tgBound: boolean; hasCode: boolean; codeAt: string | null };
export type AccessInfo = { phone: string | null; tgBound: boolean; hasCode: boolean; codeAt: string | null; staff: AccessStaff[] };
export type AccessError = "not_found" | "bad_phone" | "phone_taken" | "no_phone" | "no_key" | "bad_staff" | "inactive";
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
  const st = await q<{ id: string; name: string | null; phone: string | null; role: string; active: boolean; tg: boolean; has_code: boolean; code_at: string | null }>(db(), sql`
    select s.id, s.name, s.phone, s.role, s.active,
      (s.phone is not null and exists (select 1 from lk_tg_contacts c where c.phone = s.phone)) as tg,
      s.code_hash is not null as has_code,
      to_char(s.code_set_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as code_at
    from partner_staff s where s.partner_id = ${partnerId} order by s.active desc, s.created_at, s.id`);
  const staff: AccessStaff[] = st.map((x) => {
    const role: StaffRole = isRole(x.role) ? x.role : "accountant";
    return { id: Number(x.id), name: x.name, phone: x.phone ? formatPhone(x.phone) : null, role, roleLabel: ROLE_LABEL[role], active: x.active, tgBound: x.tg, hasCode: x.has_code, codeAt: x.code_at };
  });
  return { ok: true, phone: p.phone ? formatPhone(p.phone) : null, tgBound: p.tg, hasCode: p.has_code, codeAt: p.code_at, staff };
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

/** Сотрудник этой компании, которому можно выдать код: действующий, с телефоном (вход — по телефону и коду). */
async function codeTarget(partnerId: string, staffId: number): Promise<AccessFail | null> {
  if (!Number.isSafeInteger(staffId) || staffId < 1) return { ok: false, error: "bad_staff" };
  const [s] = await q<{ phone: string | null; active: boolean }>(db(), sql`select phone, active from partner_staff where id = ${staffId} and partner_id = ${partnerId}`);
  if (!s) return { ok: false, error: "bad_staff" };
  if (!s.phone) return { ok: false, error: "no_phone" };
  if (!s.active) return { ok: false, error: "inactive" };
  return null;
}

/** Отозвать постоянный код сотрудника (владелец): код перестаёт подходить, открытые входы закрываются, вход кодом из бота остаётся. */
export async function revokeAccessCode(partnerId: string, staffId: number, actor: string): Promise<{ ok: true; had: boolean } | AccessFail> {
  if (!actor) throw new Error("revokeAccessCode: нужен actor — кто сделал");
  if (!Number.isSafeInteger(staffId) || staffId < 1) return { ok: false, error: "bad_staff" };
  const r = await revokePermanentCode(partnerId, staffId, "owner");
  if (!r.ok) return { ok: false, error: "bad_staff" };
  await db().execute(audit("partner.code_revoke", partnerId, { staffId, had: r.had }, actor));
  return { ok: true, had: r.had };
}

/** Выдать постоянный код: `staffId` — любому действующему сотруднику компании с телефоном; без него — администратору по телефону партнёра (как раньше). Старый код перестаёт работать. Код возвращается один раз. */
export async function issueAccessCode(partnerId: string, actor: string, staffId?: number): Promise<{ ok: true; code: string } | AccessFail> {
  if (!actor) throw new Error("issueAccessCode: нужен actor — кто сделал");
  if (staffId !== undefined) {
    const bad = await codeTarget(partnerId, staffId);
    if (bad) return bad;
    const code = await issuePermanentCodeFor(partnerId, staffId);
    if (!code) return { ok: false, error: "no_key" };
    await db().execute(audit("partner.code", partnerId, { staffId }, actor));
    return { ok: true, code };
  }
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
