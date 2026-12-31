// Общая подготовка тестовых ролей кабинета партнёра (Z3052, задача плана Астры №139, О10).
// Что даёт: две вымышленные компании (Альфа, Бета), в Альфе — все роли с флагами агента, в Бете — «чужие» администратор, бухгалтер, агент
// (для проверки отказов «не своя компания»); у каждого свой вымышленный телефон и свой вход (cookie `lk_partner`), общих входов нет.
// Реальные данные не используются: телефоны из диапазона `70000…` (такой код оператора не выдаётся), id компаний с меткой `e2e-lk-`,
// запись в базу — только в пустую локальную тестовую (`TEST_DATABASE_URL`, не `DATABASE_URL`, адрес — этот компьютер).
// Без базы работают `LK_ROLE_CASES`, `roleCase`, `assertSafeTestDb`, `cookieHeaderFor`; с базой — `seedLkRoles` и `cleanupLkRoles` (по метке, чужое не трогают).
// Деньги и ссылки покупателей — отдельные файлы (`lk-money.ts` №140, `lk-links.ts` №141): они берут `seedLkRoles` и сами убирают свои строки до `cleanupLkRoles`.

import type { Sql } from "postgres";
import { homeOf, permsOf, type ActorLite, type Perm, type StaffRole } from "../../lib/access/roles";
import { LK_COOKIE, signLkToken } from "../../lib/lk/session";

/** Метка id тестовых компаний: по ней seed/cleanup находят свои строки и не трогают остальные. */
export const E2E_PARTNER_PREFIX = "e2e-lk-";
/** Начало вымышленных телефонов: `7 0000 …` — кода оператора 000 не существует, настоящему человеку номер не достанется. */
export const E2E_PHONE_PREFIX = "70000";
/** Ключ подписи входа в тестах (≥ 32 знаков; на сервере тестового приложения должен стоять тот же `TRIAL_OWN_KEY`). */
export const E2E_OWN_KEY = "e2e-lk-roles-key-not-a-real-secret-0123456789";

export type LkCompanyKey = "alfa" | "beta";
export const LK_COMPANIES: Record<LkCompanyKey, { id: string; name: string; no: number }> = {
  alfa: { id: `${E2E_PARTNER_PREFIX}alfa`, name: "Тест-компания Альфа", no: 1 },
  beta: { id: `${E2E_PARTNER_PREFIX}beta`, name: "Тест-компания Бета", no: 2 },
};

export type LkRoleKey = "admin" | "accountant" | "agent-full" | "agent-try" | "agent-api" | "agent-none";

export type LkRoleCase = {
  /** Короткое имя случая: `alfa/admin`. */
  id: string;
  company: LkCompanyKey;
  role: LkRoleKey;
  staffRole: StaffRole;
  canTry: boolean;
  canApi: boolean;
  /** 11 цифр, вымышленный. */
  phone: string;
  name: string;
  /** Куда ведёт после входа (из `homeOf`, один источник с кабинетом). */
  home: ReturnType<typeof homeOf>;
  /** Права из `permsOf` — по ним спеки решают, что должно быть доступно, а что закрыто. */
  perms: readonly Perm[];
};

type RoleDef = { role: LkRoleKey; staffRole: StaffRole; canTry: boolean; canApi: boolean; name: string };
const ROLE_DEFS: readonly RoleDef[] = [
  { role: "admin", staffRole: "admin", canTry: false, canApi: false, name: "Анна Админова" },
  { role: "accountant", staffRole: "accountant", canTry: false, canApi: false, name: "Борис Бухгалтеров" },
  { role: "agent-full", staffRole: "agent", canTry: true, canApi: true, name: "Вера Агентова" },
  { role: "agent-try", staffRole: "agent", canTry: true, canApi: false, name: "Глеб Пробников" },
  { role: "agent-api", staffRole: "agent", canTry: false, canApi: true, name: "Дарья Апишина" },
  { role: "agent-none", staffRole: "agent", canTry: false, canApi: false, name: "Егор Безправов" },
];
/** В Бете — только те роли, что нужны для проверки чужой компании. */
const BETA_ROLES: readonly LkRoleKey[] = ["admin", "accountant", "agent-full"];

function build(company: LkCompanyKey, d: RoleDef, roleNo: number): LkRoleCase {
  const actor: ActorLite = { role: d.staffRole, staffId: null, canTry: d.canTry, canApi: d.canApi };
  return {
    id: `${company}/${d.role}`,
    company,
    role: d.role,
    staffRole: d.staffRole,
    canTry: d.canTry,
    canApi: d.canApi,
    // 7 0000 · компания (1 цифра) · роль (2 цифры) · 000 → 11 цифр, у каждого случая свой
    phone: `${E2E_PHONE_PREFIX}${LK_COMPANIES[company].no}${String(roleNo).padStart(2, "0")}000`,
    name: d.name,
    home: homeOf(actor),
    perms: permsOf(actor),
  };
}

export const LK_ROLE_CASES: readonly LkRoleCase[] = [
  ...ROLE_DEFS.map((d, i) => build("alfa", d, i + 1)),
  ...ROLE_DEFS.filter((d) => BETA_ROLES.includes(d.role)).map((d) => build("beta", d, ROLE_DEFS.indexOf(d) + 1)),
];

/** Случай по имени (`"alfa/admin"` или `("alfa", "admin")`); нет такого — ошибка сразу, а не тихое «ничего». */
export function roleCase(company: LkCompanyKey, role: LkRoleKey): LkRoleCase {
  const c = LK_ROLE_CASES.find((x) => x.company === company && x.role === role);
  if (!c) throw new Error(`lk-roles: нет тестовой роли ${company}/${role}`);
  return c;
}

/** Пускают ли в базу: только `TEST_DATABASE_URL` (не `DATABASE_URL`), не при `NODE_ENV=production` и только адрес этого же компьютера. Иначе ошибка до любого запроса.
 *  (Тестовое приложение может смотреть в ту же пустую базу — совпадение `DATABASE_URL` с тестовой не помеха; рабочая база стоит на другом сервере.) */
export function assertSafeTestDb(url: string | undefined, env: NodeJS.ProcessEnv = process.env): string {
  if (!url) throw new Error("lk-roles: нет TEST_DATABASE_URL — писать в базу нельзя");
  if (env.NODE_ENV === "production") throw new Error("lk-roles: NODE_ENV=production — отказ");
  let host: string;
  try {
    host = new URL(url).hostname;
  } catch {
    throw new Error("lk-roles: TEST_DATABASE_URL не разобрать — отказ");
  }
  if (!["127.0.0.1", "localhost", "[::1]", "::1", ""].includes(host)) throw new Error(`lk-roles: база на чужом адресе (${host}) — отказ, нужна локальная пустая`);
  return url;
}

/** Заголовок `Cookie` для входа этой роли (ручки `/api/lk/*`, `request.newContext({ extraHTTPHeaders })`). Нет ключа подписи — ошибка. */
export function cookieHeaderFor(staffId: number, env: NodeJS.ProcessEnv = process.env, now = Date.now()): string {
  const token = signLkToken(staffId, now, { ...env, TRIAL_OWN_KEY: env.TRIAL_OWN_KEY ?? E2E_OWN_KEY });
  if (!token) throw new Error("lk-roles: не получилось подписать вход (ключ < 32 знаков или неверный id сотрудника)");
  return `${LK_COOKIE}=${token}`;
}

/** Cookie для `context.addCookies` Playwright: `await context.addCookies(lkCookiesFor(base, staffId))`. */
export function lkCookiesFor(baseUrl: string, staffId: number, env: NodeJS.ProcessEnv = process.env, now = Date.now()) {
  const value = cookieHeaderFor(staffId, env, now).slice(LK_COOKIE.length + 1);
  return [{ name: LK_COOKIE, value, url: baseUrl, httpOnly: true, sameSite: "Lax" as const }];
}

export type SeededLkRole = LkRoleCase & { companyId: string; staffId: number; cookie: string };
export type SeededLk = { byId: ReadonlyMap<string, SeededLkRole>; get: (company: LkCompanyKey, role: LkRoleKey) => SeededLkRole };

/**
 * Создаёт тестовые компании и сотрудников (идемпотентно: повторный вызов возвращает те же строки, флаги и роли приводит к описанным).
 * База — только `TEST_DATABASE_URL` (`assertSafeTestDb`); схема уже применена (`tools/apply-db-init.sh` или `db/init/*.sql`). Чужих строк не трогает.
 */
export async function seedLkRoles(pg: Sql, env: NodeJS.ProcessEnv = process.env): Promise<SeededLk> {
  assertSafeTestDb(env.TEST_DATABASE_URL, env);
  for (const c of Object.values(LK_COMPANIES)) {
    await pg`insert into partners (id, name, mode) values (${c.id}, ${c.name}, 'test') on conflict (id) do nothing`;
  }
  const byId = new Map<string, SeededLkRole>();
  for (const rc of LK_ROLE_CASES) {
    const companyId = LK_COMPANIES[rc.company].id;
    const [row] = await pg`
      insert into partner_staff (partner_id, phone, role, name, can_try, can_api, active)
      values (${companyId}, ${rc.phone}, ${rc.staffRole}, ${rc.name}, ${rc.canTry}, ${rc.canApi}, true)
      on conflict (phone) where phone is not null
      do update set role = excluded.role, name = excluded.name, can_try = excluded.can_try, can_api = excluded.can_api, active = true, sessions_after = null
        where partner_staff.partner_id = excluded.partner_id
      returning id`;
    if (!row) throw new Error(`lk-roles: телефон ${rc.phone} уже занят не тестовой компанией — отказ`);
    const staffId = Number(row.id);
    byId.set(rc.id, { ...rc, companyId, staffId, cookie: cookieHeaderFor(staffId, env) });
  }
  return {
    byId,
    get: (company, role) => {
      const s = byId.get(`${company}/${role}`);
      if (!s) throw new Error(`lk-roles: ${company}/${role} не создан`);
      return s;
    },
  };
}

/** Убирает ТОЛЬКО то, что создал `seedLkRoles` (по метке `e2e-lk-` и вымышленным телефонам). Строки других фикстур к этому моменту уже убраны ими. */
export async function cleanupLkRoles(pg: Sql, env: NodeJS.ProcessEnv = process.env): Promise<void> {
  assertSafeTestDb(env.TEST_DATABASE_URL, env);
  const ids = Object.values(LK_COMPANIES).map((c) => c.id);
  const staff = await pg`select id from partner_staff where partner_id = any(${ids}) and phone like ${E2E_PHONE_PREFIX + "%"}`;
  const sid = staff.map((r) => Number(r.id));
  if (sid.length) await pg`delete from lk_login_links where staff_id = any(${sid})`;
  await pg`delete from partner_staff where partner_id = any(${ids}) and phone like ${E2E_PHONE_PREFIX + "%"}`;
  await pg`delete from partners where id = any(${ids}) and not exists (select 1 from partner_staff s where s.partner_id = partners.id)`;
}
