// Общая подготовка ссылок покупателей для проверок кабинета (Z3482, задача плана Астры №141, О10). Идёт после `lk-roles.ts` (№139).
// Что даёт: тестовые менеджеры и ссылки, как их хранит бой (`managers`, `sends`, `send_events`, `db/init/014-sends.sql`; `contracts/send.ts`):
//   • две компании — Альфа и Бета из `lk-roles.ts`; в Альфе ДВА менеджера (Игорь — привязан к агенту «Вера», Ольга — к агенту «Глеб»), в Бете один (Пётр);
//   • СВОИ ссылки — у каждого менеджера свои (Игорь 5, Ольга 3, Пётр 2); ОБЩАЯ квартира — одна и та же квартира у Игоря и Ольги (две ссылки на неё);
//   • несколько событий покупателя на ссылках (открыл, посмотрел вариант, клик «консультация», «хочу другой вариант», 3D, поделился) и смены статуса менеджером.
// Реальные данные не используются: ссылки — `e2elk…` (22 знака, как настоящий токен, `TOKEN_RE`), менеджеры — `e2e-lk-mgr-…`, телефоны — `70000…`, компании — `e2e-lk-…`.
// Без базы работают `LK_MANAGER_CASES`, `LK_LINK_CASES` и помощники ниже; с базой — `seedLkLinks` и `cleanupLkLinks`.
// Запись — только в пустую локальную тестовую базу (`TEST_DATABASE_URL`, охранник из `lk-roles.ts`). Убирает ТОЛЬКО своё: по метке и по компании `e2e-lk-`.
// Порядок уборки: `cleanupLkLinks` ДО `cleanupLkRoles` (ссылки ссылаются на компании).

import type { Sql } from "postgres";
import { E2E_PARTNER_PREFIX, E2E_PHONE_PREFIX, LK_COMPANIES, assertSafeTestDb, roleCase, seedLkRoles, type LkCompanyKey, type LkRoleKey, type SeededLk } from "./lk-roles";

/** Начало id ссылок покупателя: 5 знаков метки + 17 — вместе 22, как у настоящего токена. */
export const E2E_SEND_PREFIX = "e2elk";
/** Начало id тестовых менеджеров. */
export const E2E_MANAGER_PREFIX = `${E2E_PARTNER_PREFIX}mgr-`;

/** Токен нужной длины (22 знака из base64url) с меткой в начале: `tok("a1-sent")` → `e2elka1-sent___________`. */
const tok = (name: string): string => {
  const t = `${E2E_SEND_PREFIX}${name}`.padEnd(22, "_");
  if (t.length !== 22) throw new Error(`lk-links: имя «${name}» длиннее 17 знаков`);
  return t;
};

export type LkManagerKey = "alfa-igor" | "alfa-olga" | "beta-petr";
export type LkManagerCase = {
  key: LkManagerKey;
  company: LkCompanyKey;
  /** id менеджера в `managers`. */
  id: string;
  name: string;
  /** Страница менеджера `/manager#<ключ>`: ключ 22 знака, с меткой. */
  pageKey: string;
  /** Какой сотрудник кабинета — этот человек (по телефону привязки `connect_phone`). */
  staff: { company: LkCompanyKey; role: LkRoleKey };
  publicPhone: string;
  publicTelegram: string;
};

const MANAGER_DEFS: readonly { key: LkManagerKey; company: LkCompanyKey; name: string; role: LkRoleKey; n: number }[] = [
  { key: "alfa-igor", company: "alfa", name: "Игорь Ссылкин", role: "agent-full", n: 1 },
  { key: "alfa-olga", company: "alfa", name: "Ольга Показова", role: "agent-try", n: 2 },
  { key: "beta-petr", company: "beta", name: "Пётр Бетов", role: "agent-full", n: 1 },
];

export const LK_MANAGER_CASES: readonly LkManagerCase[] = MANAGER_DEFS.map((d) => ({
  key: d.key,
  company: d.company,
  id: `${E2E_MANAGER_PREFIX}${d.key}`,
  name: d.name,
  pageKey: tok(`m-${d.key}`),
  staff: { company: d.company, role: d.role },
  // 7 0000 · 9 · компания (1) · номер менеджера (1) · 000 → свои, не совпадают с телефонами сотрудников (там после 70000 идёт компания, не 9)
  publicPhone: `${E2E_PHONE_PREFIX}9${LK_COMPANIES[d.company].no}${d.n}000`,
  publicTelegram: `e2e_lk_${d.key.replace("-", "_")}`,
}));

/** Общая квартира: одна и та же у Игоря и Ольги (две ссылки на неё). */
export const SHARED_APARTMENT = `${E2E_PARTNER_PREFIX}flat-obshchaya`;

export type LkEvent = { kind: string; payload: Record<string, unknown>; minutesAfter: number };
export type LkLinkCase = {
  /** Короткое имя ссылки (для спеков). */
  key: string;
  manager: LkManagerKey;
  id: string;
  apartmentId: string;
  status: "sent" | "opened" | "engaged" | "contacted" | "meeting" | "deal" | "lost";
  createdVia: "bot" | "page" | "crm";
  revoked: boolean;
  /** Сколько минут назад создана ссылка. */
  minutesAgo: number;
  events: readonly LkEvent[];
};

const ev = (kind: string, minutesAfter: number, payload: Record<string, unknown> = {}): LkEvent => ({ kind, payload: { kind, ...payload }, minutesAfter });
const st = (from: string, to: string, by: LkManagerKey, minutesAfter: number): LkEvent => ({ kind: "status", payload: { from, to, by: `${E2E_MANAGER_PREFIX}${by}` }, minutesAfter });

const link = (key: string, manager: LkManagerKey, o: Partial<Omit<LkLinkCase, "key" | "manager" | "id">>): LkLinkCase => ({
  key,
  manager,
  id: tok(key),
  apartmentId: `${E2E_PARTNER_PREFIX}flat-${key}`,
  status: "sent",
  createdVia: "bot",
  revoked: false,
  minutesAgo: 600,
  events: [],
  ...o,
});

export const LK_LINK_CASES: readonly LkLinkCase[] = [
  // Игорь (Альфа): 5 своих
  link("a1-sent", "alfa-igor", { minutesAgo: 900 }),
  link("a1-opened", "alfa-igor", { status: "opened", minutesAgo: 800, events: [ev("designer_open", 10)] }),
  link("a1-engaged", "alfa-igor", {
    status: "engaged",
    createdVia: "page",
    minutesAgo: 700,
    events: [ev("designer_open", 5), ev("variant_view", 8, { variant: "v1" }), ev("manager_contact_click", 12, { purpose: "consult", channel: "telegram" }), ev("alternative_request", 20, { reason: "price" })],
  }),
  link("a1-revoked", "alfa-igor", { status: "opened", revoked: true, minutesAgo: 650, events: [ev("designer_open", 3)] }),
  link("a1-shared", "alfa-igor", { apartmentId: SHARED_APARTMENT, status: "opened", minutesAgo: 400, events: [ev("designer_open", 7), ev("flat3d_open", 9)] }),
  // Ольга (Альфа): 3 своих, одна — на общую квартиру
  link("a2-opened", "alfa-olga", { status: "opened", minutesAgo: 500, events: [ev("designer_open", 4), ev("designer_open", 90), ev("item_swap", 95, { items: ["sofa-1"] })] }),
  link("a2-lost", "alfa-olga", { status: "lost", minutesAgo: 450, events: [ev("designer_open", 6), st("opened", "lost", "alfa-olga", 60)] }),
  link("a2-shared", "alfa-olga", { apartmentId: SHARED_APARTMENT, createdVia: "crm", minutesAgo: 300 }),
  // Пётр (Бета): 2 своих — чужая компания, в списках Альфы быть не должны
  link("b1-opened", "beta-petr", { status: "opened", minutesAgo: 200, events: [ev("designer_open", 2)] }),
  link("b1-deal", "beta-petr", { status: "deal", minutesAgo: 150, events: [ev("designer_open", 3), ev("share", 15), st("engaged", "deal", "beta-petr", 80)] }),
];

// ── помощники без базы ──────────────────────────────────────────────────────────────────────────────────────────────
export const managerCase = (key: LkManagerKey): LkManagerCase => {
  const m = LK_MANAGER_CASES.find((x) => x.key === key);
  if (!m) throw new Error(`lk-links: нет тестового менеджера ${key}`);
  return m;
};

export const linkCase = (key: string): LkLinkCase => {
  const l = LK_LINK_CASES.find((x) => x.key === key);
  if (!l) throw new Error(`lk-links: нет тестовой ссылки ${key}`);
  return l;
};

/** Свои ссылки менеджера (в порядке списка). */
export const linksOfManager = (key: LkManagerKey): LkLinkCase[] => LK_LINK_CASES.filter((l) => l.manager === key);

/** Все ссылки компании — то, что видит администратор компании. */
export const linksOfCompany = (company: LkCompanyKey): LkLinkCase[] => LK_LINK_CASES.filter((l) => managerCase(l.manager).company === company);

/** Ссылки на общую квартиру. */
export const sharedLinks = (): LkLinkCase[] => LK_LINK_CASES.filter((l) => l.apartmentId === SHARED_APARTMENT);

export const eventCount = (l: LkLinkCase): number => l.events.length;

// ── с базой ──────────────────────────────────────────────────────────────────────────────────────────────────────────
export type SeededLkManager = LkManagerCase & { companyId: string; staffId: number };
export type SeededLkLinks = {
  roles: SeededLk;
  managers: ReadonlyMap<LkManagerKey, SeededLkManager>;
  links: ReadonlyMap<string, LkLinkCase & { companyId: string }>;
};

/**
 * Создаёт менеджеров, ссылки и события. Идемпотентно: повтор возвращает те же строки, события пересоздаются (без дублей).
 * Сперва `seedLkRoles` (компании и сотрудники). Менеджер с чужой компанией под тем же id — ошибка, чужая строка не меняется.
 * `now` — точка отсчёта времени (по умолчанию сейчас): ссылки создаются «N минут назад», события — через M минут после создания.
 */
export async function seedLkLinks(pg: Sql, env: NodeJS.ProcessEnv = process.env, now: Date = new Date()): Promise<SeededLkLinks> {
  assertSafeTestDb(env.TEST_DATABASE_URL, env);
  const roles = await seedLkRoles(pg, env);
  const managers = new Map<LkManagerKey, SeededLkManager>();
  for (const m of LK_MANAGER_CASES) {
    const companyId = LK_COMPANIES[m.company].id;
    const staff = roles.get(m.staff.company, m.staff.role);
    const connect = roleCase(m.staff.company, m.staff.role).phone;
    const [row] = await pg`
      insert into managers (id, partner_id, display_name, public_phone, public_telegram, connect_phone, page_key, active)
      values (${m.id}, ${companyId}, ${m.name}, ${m.publicPhone}, ${m.publicTelegram}, ${connect}, ${m.pageKey}, true)
      on conflict (id) do update set display_name = excluded.display_name, public_phone = excluded.public_phone, public_telegram = excluded.public_telegram,
        connect_phone = excluded.connect_phone, active = true
        where managers.partner_id = excluded.partner_id
      returning id`;
    if (!row) throw new Error(`lk-links: менеджер ${m.id} уже есть у другой компании — отказ`);
    managers.set(m.key, { ...m, companyId, staffId: staff.staffId });
  }
  const links = new Map<string, LkLinkCase & { companyId: string }>();
  for (const l of LK_LINK_CASES) {
    const m = managers.get(l.manager)!;
    const created = new Date(now.getTime() - l.minutesAgo * 60_000);
    const opened = l.events.some((e) => e.kind === "designer_open") ? new Date(created.getTime() + (l.events.find((e) => e.kind === "designer_open")!.minutesAfter) * 60_000) : null;
    const [row] = await pg`
      insert into sends (id, partner_id, apartment_id, manager_id, status, created_via, revoked, opened_at, status_at, created_at)
      values (${l.id}, ${m.companyId}, ${l.apartmentId}, ${m.id}, ${l.status}, ${l.createdVia}, ${l.revoked}, ${opened}, ${created}, ${created})
      on conflict (id) do update set apartment_id = excluded.apartment_id, manager_id = excluded.manager_id, status = excluded.status, created_via = excluded.created_via,
        revoked = excluded.revoked, opened_at = excluded.opened_at, status_at = excluded.status_at, created_at = excluded.created_at
        where sends.partner_id = excluded.partner_id
      returning id`;
    if (!row) throw new Error(`lk-links: ссылка ${l.id} уже есть у другой компании — отказ`);
    await pg`delete from send_events where send_id = ${l.id}`;
    for (const e of l.events) {
      await pg`insert into send_events (send_id, kind, payload, created_at) values (${l.id}, ${e.kind}, ${pg.json(e.payload as never)}, ${new Date(created.getTime() + e.minutesAfter * 60_000)})`;
    }
    links.set(l.key, { ...l, companyId: m.companyId });
  }
  return { roles, managers, links };
}

/** Убирает ТОЛЬКО созданное `seedLkLinks`: менеджеры `e2e-lk-mgr-…` и ссылки `e2elk…` тестовых компаний `e2e-lk-…` (с их событиями и сигналами). Чужое остаётся. */
export async function cleanupLkLinks(pg: Sql, env: NodeJS.ProcessEnv = process.env): Promise<void> {
  assertSafeTestDb(env.TEST_DATABASE_URL, env);
  const own = await pg`select id from sends where partner_id like ${E2E_PARTNER_PREFIX + "%"} and id like ${E2E_SEND_PREFIX + "%"}`;
  const ids = own.map((r) => String(r.id));
  if (ids.length) {
    await pg`delete from signal_outbox where send_id = any(${ids})`;
    await pg`delete from send_events where send_id = any(${ids})`;
    await pg`delete from sends where id = any(${ids})`;
  }
  await pg`delete from managers where partner_id like ${E2E_PARTNER_PREFIX + "%"} and id like ${E2E_MANAGER_PREFIX + "%"}`;
}
