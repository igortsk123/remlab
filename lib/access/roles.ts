// Права людей компании-партнёра — одна таблица на весь сайт (Z177 зона А, план Astra § 1.1 и § 10, контракт kontrakt-A § 3).
// Чистые функции, без базы: их зовут сервер (ручки, страницы) и экран (меню, кнопки). Экрану сервер не верит — проверяет сам тем же `can`.
// Роль и флаги агента сервер берёт из базы на КАЖДОМ запросе (`lib/access/actor.ts`): остановили или сняли флаг — права пропали сразу.
//
// Роли: admin — администратор компании (всё); accountant — бухгалтер (деньги смотрит, генерации не тратит, задания — только чтение);
// agent — агент-риэлтор (своего баланса нет, тратит пакет компании; /try и загрузка — флаг can_try, API личным ключом — can_api; видит только свои задания
// и вместо остатка — «можно / пакет кончился»). Ключ компании (Bearer без сотрудника) — как администратор, но только API.

export type StaffRole = "admin" | "accountant" | "agent";
export const STAFF_ROLES: readonly StaffRole[] = ["admin", "accountant", "agent"];
export const isStaffRole = (v: unknown): v is StaffRole => typeof v === "string" && (STAFF_ROLES as readonly string[]).includes(v);

export const PERMS = [
  "company.manage",       // реквизиты, адрес и секрет вебхука
  "staff.manage",         // сотрудники и агенты, их флаги, личные ключи агентов, отзыв постоянного кода у своих
  "keys.company",         // ключи компании
  "finance.view",         // остаток, лимит, история, счета
  "finance.invoice",      // выставить счёт, заявка на пополнение
  "balance.can_generate", // «можно создать / пакет кончился» без цифр
  "plans.create.try",     // новый /try со входом
  "plans.create.lk",      // загрузка в кабинете
  "plans.create.api",     // загрузка ключом API
  "plans.view.all",       // все задания компании
  "plans.view.own",       // свои задания
  "plans.edit",           // редактор, подтверждение, подпись задания (агент — только своё)
  "plans.extend",         // продлить тур (−1 из пакета)
  "plans.revoke",         // снять тур
  "docs.view",            // документация API
] as const;
export type Perm = (typeof PERMS)[number];

/** Кто действует — то, что нужно для решения о праве. `role: "company_key"` — запрос ключом компании (без сотрудника). */
export type ActorLite = { role: StaffRole | "company_key"; staffId: number | null; canTry: boolean; canApi: boolean;
  /** Компания остановлена (решения директора №2, п. 8): только чтение — история, счета, отчёты; без трат, новых заданий и правок. */
  readOnly?: boolean };

/** Что остаётся остановленной компании. */
export const READ_PERMS: readonly Perm[] = ["finance.view", "plans.view.all", "plans.view.own", "docs.view"];

const ADMIN: readonly Perm[] = PERMS;
const ACCOUNTANT: readonly Perm[] = ["finance.view", "finance.invoice", "balance.can_generate", "plans.view.all", "docs.view"];
const COMPANY_KEY: readonly Perm[] = ["plans.create.api", "plans.view.all", "plans.extend", "plans.revoke", "balance.can_generate", "finance.view"];

function agentPerms(a: ActorLite): Perm[] {
  const p: Perm[] = ["balance.can_generate", "plans.view.own", "plans.edit"];
  if (a.canTry) p.push("plans.create.try", "plans.create.lk");
  if (a.canApi) p.push("plans.create.api", "docs.view");
  return p;
}

/** Все права действующего (для меню и кнопок). */
export function permsOf(a: ActorLite): Perm[] {
  const all = rolePerms(a);
  return a.readOnly ? all.filter((p) => READ_PERMS.includes(p)) : all;
}

function rolePerms(a: ActorLite): Perm[] {
  switch (a.role) {
    case "admin": return [...ADMIN];
    case "accountant": return [...ACCOUNTANT];
    case "agent": return agentPerms(a);
    case "company_key": return [...COMPANY_KEY];
  }
}

/** Задание, о котором спрашивают: кто его создал (`trial_jobs.created_by_staff_id`, null — ключ компании / до миграции 095). */
export type JobOwner = { createdBy: number | null };

/** Может ли `a` сделать `p` (с заданием `job` — для прав на конкретное задание: агенту — только своё). */
export function can(a: ActorLite, p: Perm, job?: JobOwner): boolean {
  const perms = permsOf(a);
  if (job && (p === "plans.edit" || p === "plans.view.own")) {
    if (p === "plans.view.own" && perms.includes("plans.view.all")) return true;   // видит все — видит и это
    if (!perms.includes(p)) return false;
    return a.role !== "agent" || (job.createdBy !== null && job.createdBy === a.staffId);   // агент — только своё
  }
  return perms.includes(p);
}

/** Видит ли действующий конкретное задание. */
export const canView = (a: ActorLite, job: JobOwner): boolean => can(a, "plans.view.all") || can(a, "plans.view.own", job);

/** Куда вести после входа: агента — сразу на /try (если можно), бухгалтера — к лимиту, остальных — к заданиям. */
export function homeOf(a: ActorLite): "/try" | "/lk/limit" | "/lk/zadaniya" {
  if (a.role === "agent") return a.canTry ? "/try" : "/lk/zadaniya";
  return a.role === "accountant" ? "/lk/limit" : "/lk/zadaniya";
}

export const ROLE_TITLE: Record<StaffRole, string> = { admin: "Администратор", accountant: "Бухгалтер", agent: "Агент" };
