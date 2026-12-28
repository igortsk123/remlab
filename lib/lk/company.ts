// «Компания» партнёра (Z139, макет z139/maket-1): реквизиты и сотрудники. Всё — только для администратора компании (проверка роли в ручках `gate`).
// Сотрудник = телефон + имя + роль; вход — по телефону (код из бота, `lib/lk/login-code.ts`). Сотрудника не удаляют, а останавливают (его действия в истории остаются);
// себя остановить нельзя и последнего администратора — тоже. Один номер — одна компания (`partner_staff_phone_uq` и телефон партнёра в «Админ»).
// Z177 зона А: роль `agent` и флаги `canTry` (новый /try и загрузка в кабинете) и `canApi` (API личным ключом); у других ролей флаги всегда false.
// Права ролей — `lib/access/roles.ts`. Остановили агента или сняли `canApi` — его личные ключи не принимаются сразу (`lib/partner-api/keys.ts`).

import { sql, type SQL } from "drizzle-orm";
import { accessEvent, lkStaffActor } from "@/lib/access/events";
import { db } from "@/lib/db";
import { rows } from "@/lib/trial/sql";
import { formatPhone, normalizePhone } from "@/lib/lk/phone";
import { auditInsert } from "@/lib/admin/audit";
import { STAFF_MAX, checkCompany, cleanStaffName, companyMissing, isRole, type Company, type CompanyError, type StaffRole } from "@/lib/lk/company-view";

type Tx = Parameters<Parameters<ReturnType<typeof db>["transaction"]>[0]>[0];
const q = async <T>(ex: Pick<Tx, "execute">, s: SQL): Promise<T[]> => (await ex.execute(s)) as unknown as T[];

export type StaffItem = { id: number; name: string | null; phone: string | null; role: StaffRole; active: boolean; lastLogin: string | null; canTry: boolean; canApi: boolean };

/** Флаг агента из запроса: нет — не менять (undefined), не логическое — ошибка (null). */
const flag = (v: unknown): boolean | null | undefined => (v === undefined ? undefined : typeof v === "boolean" ? v : null);
export type CompanyData = { code: string; company: Company; missing: string[]; staff: StaffItem[] };

export type CompanyFail = { ok: false; error: CompanyError | "not_found" };
export type StaffError = "not_found" | "bad_phone" | "bad_name" | "bad_role" | "phone_taken" | "too_many" | "self" | "last_admin" | "bad_change";
export type StaffFail = { ok: false; error: StaffError };

/** Код ответа ручек по ошибке сотрудника. */
export const STAFF_STATUS: Record<StaffError, number> = {
  not_found: 404, bad_phone: 400, bad_name: 400, bad_role: 400, bad_change: 400, phone_taken: 409, too_many: 409, self: 409, last_admin: 409,
};

const audit = (action: string, partnerId: string, detail: Record<string, unknown>, staffId: number) =>
  auditInsert(action, partnerId, detail, lkStaffActor(staffId));

type CompanyRow = { id: string; legal_name: string | null; inn: string | null; kpp: string | null; ogrn: string | null; address: string | null };
const companyOf = (r: CompanyRow): Company => ({ name: r.legal_name ?? "", inn: r.inn ?? "", kpp: r.kpp ?? "", ogrn: r.ogrn ?? "", address: r.address ?? "" });

export async function companyData(partnerId: string): Promise<CompanyData | null> {
  const [p] = await rows<CompanyRow>(sql`select id, legal_name, inn, kpp, ogrn, address from partners where id = ${partnerId}`);
  if (!p) return null;
  const st = await rows<{ id: string; name: string | null; phone: string | null; role: StaffRole; active: boolean; last_login: string | null; can_try: boolean; can_api: boolean }>(sql`
    select id, name, phone, role, active, to_char(last_login_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as last_login, can_try, can_api
    from partner_staff where partner_id = ${partnerId} order by active desc, created_at, id`);
  const company = companyOf(p);
  return {
    code: p.id,
    company,
    missing: companyMissing(company),
    staff: st.map((s) => ({ id: Number(s.id), name: s.name, phone: s.phone ? formatPhone(s.phone) : null, role: s.role, active: s.active, lastLogin: s.last_login,
      canTry: s.role === "agent" && s.can_try, canApi: s.role === "agent" && s.can_api })),
  };
}

/** Сохранить реквизиты целиком (пустые КПП/ОГРН/адрес — очистить). Что было → что стало — в журнал. */
export async function saveCompany(partnerId: string, input: Partial<Record<keyof Company, unknown>>, staffId: number): Promise<({ ok: true } & { data: CompanyData }) | CompanyFail> {
  const c = checkCompany(input);
  if (!c.ok) return c;
  const done = await db().transaction(async (tx) => {
    const [p] = await q<CompanyRow>(tx, sql`select id, legal_name, inn, kpp, ogrn, address from partners where id = ${partnerId} for update`);
    if (!p) return false;
    const before = companyOf(p);
    const after = c.company;
    if (JSON.stringify(before) !== JSON.stringify(after)) {
      await tx.execute(sql`update partners set legal_name = ${after.name}, inn = ${after.inn}, kpp = ${after.kpp || null}, ogrn = ${after.ogrn || null}, address = ${after.address || null} where id = ${partnerId}`);
      await tx.execute(audit("lk.company", partnerId, { before, after }, staffId));
    }
    return true;
  });
  if (!done) return { ok: false, error: "not_found" };
  return { ok: true, data: (await companyData(partnerId))! };
}

/** Добавить сотрудника: телефон (обязателен), имя (необязательно), роль. Телефон уже у другой компании (сотрудник или телефон партнёра в «Админ») — `phone_taken`. */
export async function addStaff(partnerId: string, input: { phone: unknown; name: unknown; role: unknown; canTry?: unknown; canApi?: unknown }, staffId: number): Promise<{ ok: true; id: number } | StaffFail> {
  const phone = normalizePhone(input.phone);
  if (!phone) return { ok: false, error: "bad_phone" };
  const name = cleanStaffName(input.name);
  if (name === undefined) return { ok: false, error: "bad_name" };
  if (!isRole(input.role)) return { ok: false, error: "bad_role" };
  const role = input.role;
  const fTry = flag(input.canTry), fApi = flag(input.canApi);
  if (fTry === null || fApi === null) return { ok: false, error: "bad_change" };
  // агент без флагов — с /try (основная работа риэлтора), без API; у других ролей флаги не хранятся
  const canTry = role === "agent" ? fTry ?? true : false, canApi = role === "agent" ? fApi ?? false : false;
  return db().transaction(async (tx): Promise<{ ok: true; id: number } | StaffFail> => {
    const [p] = await q<{ id: string }>(tx, sql`select id from partners where id = ${partnerId} for update`);
    if (!p) return { ok: false, error: "not_found" };
    const [n] = await q<{ n: number }>(tx, sql`select count(*)::int as n from partner_staff where partner_id = ${partnerId}`);
    if ((n?.n ?? 0) >= STAFF_MAX) return { ok: false, error: "too_many" };
    const [t] = await q<{ n: number }>(tx, sql`select (select count(*) from partner_staff where phone = ${phone}) + (select count(*) from partners where phone = ${phone} and id <> ${partnerId}) as n`);
    if (Number(t?.n ?? 0) > 0) return { ok: false, error: "phone_taken" };
    const [made] = await q<{ id: string }>(tx, sql`insert into partner_staff (partner_id, phone, name, role, can_try, can_api)
      values (${partnerId}, ${phone}, ${name}, ${role}, ${canTry}, ${canApi}) returning id`);
    await tx.execute(audit("lk.staff.add", partnerId, { staffId: Number(made!.id), role, canTry, canApi }, staffId));
    return { ok: true, id: Number(made!.id) };
  });
}

/**
 * Изменить сотрудника: роль, имя и/или «остановить вход / вернуть». Правила: себя остановить нельзя (`self`), последнего действующего администратора
 * остановить или сделать бухгалтером нельзя (`last_admin`), вернуть остановленного можно всегда. Партнёр блокируется на время правки — два клика не обойдут «последнего».
 */
export async function changeStaff(partnerId: string, staffId: number, actorStaffId: number,
  input: { role?: unknown; active?: unknown; name?: unknown; canTry?: unknown; canApi?: unknown }): Promise<{ ok: true } | StaffFail> {
  const role = input.role === undefined ? undefined : isRole(input.role) ? input.role : null;
  if (role === null) return { ok: false, error: "bad_role" };
  if (input.active !== undefined && typeof input.active !== "boolean") return { ok: false, error: "bad_change" };
  const name = input.name === undefined ? undefined : cleanStaffName(input.name);
  if (name === undefined && input.name !== undefined) return { ok: false, error: "bad_name" };
  const fTry = flag(input.canTry), fApi = flag(input.canApi);
  if (fTry === null || fApi === null) return { ok: false, error: "bad_change" };
  if (role === undefined && input.active === undefined && name === undefined && fTry === undefined && fApi === undefined) return { ok: false, error: "bad_change" };
  return db().transaction(async (tx): Promise<{ ok: true } | StaffFail> => {
    await tx.execute(sql`select id from partners where id = ${partnerId} for update`);
    const [s] = await q<{ role: StaffRole; active: boolean; can_try: boolean; can_api: boolean }>(tx, sql`
      select role, active, can_try, can_api from partner_staff where id = ${staffId} and partner_id = ${partnerId} for update`);
    if (!s) return { ok: false, error: "not_found" };
    const nextRole = role ?? s.role;
    const nextActive = input.active ?? s.active;
    if (nextRole !== "agent" && (fTry || fApi)) return { ok: false, error: "bad_change" };   // флаги — только у агента
    // стал агентом без флагов — как при добавлении (/try да, API нет); перестал быть агентом — флаги снимаются
    const nextTry = nextRole !== "agent" ? false : fTry ?? (s.role === "agent" ? s.can_try : true);
    const nextApi = nextRole !== "agent" ? false : fApi ?? (s.role === "agent" ? s.can_api : false);
    if (staffId === actorStaffId && !nextActive) return { ok: false, error: "self" };
    const leavesAdmin = s.active && s.role === "admin" && (!nextActive || nextRole !== "admin");
    if (leavesAdmin) {
      const [o] = await q<{ n: number }>(tx, sql`select count(*)::int as n from partner_staff where partner_id = ${partnerId} and active and role = 'admin' and id <> ${staffId}`);
      if ((o?.n ?? 0) < 1) return { ok: false, error: "last_admin" };
    }
    await tx.execute(sql`update partner_staff set role = ${nextRole}, active = ${nextActive}, name = ${name === undefined ? sql`name` : name},
      can_try = ${nextTry}, can_api = ${nextApi} where id = ${staffId}`);
    await tx.execute(audit("lk.staff.change", partnerId, { staffId,
      before: { role: s.role, active: s.active, canTry: s.can_try, canApi: s.can_api }, after: { role: nextRole, active: nextActive, canTry: nextTry, canApi: nextApi } }, actorStaffId));
    return { ok: true };
  });
}

/** Запомнить вход сотрудника (для колонки «Последний вход») и событие `login.success`. Сбой записи вход не ломает. */
export async function markLogin(staffId: number): Promise<void> {
  try {
    const [r] = await rows<{ partner_id: string }>(sql`update partner_staff set last_login_at = now() where id = ${staffId} returning partner_id`);
    if (r) await accessEvent("login.success", { partnerId: r.partner_id, staffId, actor: lkStaffActor(staffId) });
  } catch {
    /* только отметка времени */
  }
}
