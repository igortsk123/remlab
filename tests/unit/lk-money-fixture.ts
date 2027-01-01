// Общая заготовка для денежных тестов кабинета (план Астры №061, Z2848+): пустая БД теста с рабочей схемой и ИСКУССТВЕННЫЕ данные —
// компании, пакеты (пополнения журнала), задания и счета. Зачем: каждый тест «оплата / резерв / возврат / истечение…» (063–073) заводит
// одни и те же строки одним способом, а не своими руками, и ни один не может задеть чужое.
//
// Правила (по уроку 30.12: тесты с `delete from partners` стёрли данные стенда):
//   • база — только локальная (127.0.0.1/localhost/::1) и только из TEST_DATABASE_URL; чужой адрес — отказ до первого запроса;
//   • всё наше имеет id с приставкой `lkm-` (имя «ЛКМ …», почта `…@example.test`); чистим ТОЛЬКО их, ни одного `delete` без этого условия;
//   • чужие строки не трогаем и не считаем «грязью»: файлы DB-тестов идут по одному под общим замком (`_trial-db-lock.ts`).
// Гоняется только при TEST_DATABASE_URL; без него тест, который берёт заготовку, пропускается (`describe.skipIf(!moneyDbUrl())`).

import { promises as fs } from "node:fs";
import path from "node:path";
import type postgresT from "postgres";
import { lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

export const MONEY_PREFIX = "lkm-";
export const MONEY_LOCK_WAIT_MS = 600_000;
const SCHEMA_LOCK_KEY = 2026110999;   // тот же замок схемы, что у прочих DB-тестов: два файла не накатывают схему одновременно

export type MoneySql = ReturnType<typeof postgresT>;

export type MoneyPartnerOpts = { mode?: "test" | "live"; name?: string; email?: string | null; stopped?: boolean };
export type MoneyPackOpts = { qty: number; kind?: "test" | "paid"; priceRub?: number | null; at?: Date | string; note?: string; staffId?: number | null };
export type MoneyJobOpts = { status?: "queued" | "running" | "done" | "failed" | "cancelled" | "expired"; ref?: string; at?: Date | string; staffId?: number | null; resultJson?: unknown };
export type MoneyInvoiceOpts = { qty: number; unitRub: number; status?: "open" | "done"; staffId?: number | null; at?: Date | string };

export function moneyDbUrl(): string | undefined {
  const u = process.env.TEST_DATABASE_URL;
  return u && u.trim() ? u : undefined;
}

/** Отказ, если адрес не локальный: заготовка пишет и стирает строки, чужому серверу (стенд, прод) здесь делать нечего. */
export function assertLocalTestDb(url: string): void {
  let host: string;
  try {
    host = new URL(url).hostname.replace(/^\[|\]$/g, "");
  } catch {
    throw new Error("TEST_DATABASE_URL: не адрес базы");
  }
  if (!["127.0.0.1", "localhost", "::1"].includes(host)) {
    throw new Error(`TEST_DATABASE_URL: хост «${host}» не локальный — денежные тесты идут только на своей пустой базе`);
  }
}

/** Имя нашей строки: id партнёра обязан начинаться с приставки, иначе помощник откажет (чужой id нельзя ни завести, ни стереть). */
export function moneyId(suffix: string): string {
  const s = suffix.startsWith(MONEY_PREFIX) ? suffix : MONEY_PREFIX + suffix;
  if (!/^[a-z0-9][a-z0-9-]{1,39}$/.test(s)) throw new Error(`id «${s}» не подходит под partners.id (a-z, 0-9, дефис, до 40 знаков)`);
  return s;
}

export type MoneyDb = {
  sql: MoneySql;
  url: string;
  /** Компания (partners). Возвращает её id (с приставкой). */
  company(suffix: string, o?: MoneyPartnerOpts): Promise<string>;
  /** Сотрудник компании (partner_staff). Возвращает его номер. */
  staff(partnerId: string, role?: "admin" | "accountant" | "agent"): Promise<number>;
  /** Пакет — пополнение журнала (kind test/paid, +qty). Возвращает номер строки журнала. */
  pack(partnerId: string, o: MoneyPackOpts): Promise<number>;
  /** Задание партнёра (trial_jobs) с минимальным набором полей. Возвращает его id. */
  job(partnerId: string, jobSuffix: string, o?: MoneyJobOpts): Promise<string>;
  /** Резерв под задание (−1) и закрытие: charge (0) или refund (+1) — по тем же правилам журнала, что у приёма. */
  reserve(partnerId: string, jobId: string, at?: Date | string): Promise<number>;
  settle(partnerId: string, jobId: string, kind: "charge" | "refund", at?: Date | string): Promise<number>;
  /** Счёт на пополнение (partner_topup_requests). Возвращает его номер. */
  invoice(partnerId: string, o: MoneyInvoiceOpts): Promise<number>;
  /** Доступный остаток по журналу = сумма qty. */
  balance(partnerId: string): Promise<number>;
  /** Сколько строк с нашей приставкой осталось во ВСЕХ таблицах, где есть partner_id (+ сами компании) — по схеме, не по списку. */
  leftovers(): Promise<number>;
  /** Стереть только наше (по приставке), в порядке внешних ключей. Чужое не трогает. */
  wipe(): Promise<void>;
  /** Снять замок и закрыть соединения. Наше стирает (wipe) перед закрытием. */
  close(): Promise<void>;
};

const like = `${MONEY_PREFIX}%`;
const STAFF_TABLE = "partner_staff";
const at = (v?: Date | string): Date => (v === undefined ? new Date() : v instanceof Date ? v : new Date(v));

/**
 * Открыть денежную БД теста: замок, соединение, применить схему `db/init` (идемпотентна), стереть остатки прошлого прогона (только наши).
 * Схему накатываем как другие DB-тесты (без 002-: каркас Stage 1, не нужен и не идемпотентен на общей базе).
 */
export async function openMoneyDb(url: string | undefined = moneyDbUrl()): Promise<MoneyDb> {
  if (!url) throw new Error("TEST_DATABASE_URL не задан — денежные тесты без базы не идут");
  assertLocalTestDb(url);
  const lock: TrialDbLock = await lockTrialDb(url);
  const postgres = (await import("postgres")).default;
  const sql = postgres(url, { max: 4, onnotice: () => undefined });
  try {
    const initDir = path.join(process.cwd(), "db/init");
    await sql.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(${SCHEMA_LOCK_KEY})`;
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) {
        await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
      }
    });
  } catch (e) {
    await sql.end({ timeout: 1 }).catch(() => undefined);
    await lock.release().catch(() => undefined);
    throw e;
  }

  const own = (partnerId: string): string => {
    if (!partnerId.startsWith(MONEY_PREFIX)) throw new Error(`«${partnerId}» не наша компания (нет приставки ${MONEY_PREFIX}) — заготовка с ней не работает`);
    return partnerId;
  };

  // Таблицы с partner_id находим по схеме (только настоящие таблицы — у вьюх удалять нечего): новая таблица денег или заданий не останется неучтённой.
  const partnerTables = async (): Promise<string[]> =>
    (await sql`
      select c.table_name from information_schema.columns c
      join information_schema.tables t on t.table_schema = c.table_schema and t.table_name = c.table_name and t.table_type = 'BASE TABLE'
      where c.table_schema = current_schema() and c.column_name = 'partner_id' and c.table_name <> 'partners' order by c.table_name`).map((r) => String(r.table_name));

  const wipe = async (): Promise<void> => {
    // Порядок: сперва всё, что ссылается на сотрудников (задания, журнал, счета, ключи…), сотрудники — последними, потом компании.
    // Иначе сотрудник стирается раньше заданий, связь задания с ним обнуляется («сотрудника удалили — автор пуст»), и два задания разных сотрудников
    // с одним номером совпадают по уникальному ключу (партнёр, автор 0, номер) — очистка падает (23505) и оставляет хвост.
    // Прочие внешние ключи — проходами: что не удалилось (нужные дети ещё живы) — в следующий проход; зависшее после всех проходов — ошибка, а не тихий хвост.
    let pending = (await partnerTables()).sort((a, b) => Number(a === STAFF_TABLE) - Number(b === STAFF_TABLE));
    for (let pass = 0; pass < 6 && pending.length; pass++) {
      const next: string[] = [];
      for (const t of pending) {
        try {
          await sql.begin((tx) => tx.unsafe(`delete from "${t}" where partner_id like $1`, [like]));
        } catch (e) {
          if ((e as { code?: string }).code === "23503") next.push(t);
          else throw e;
        }
      }
      pending = next;
    }
    if (pending.length) throw new Error(`не стёрлись (внешние ключи): ${pending.join(", ")}`);
    await sql`delete from partners where id like ${like}`;
  };

  const leftovers = async (): Promise<number> => {
    const tables = await partnerTables();
    let n = Number((await sql`select count(*)::int as n from partners where id like ${like}`)[0]!.n);
    for (const t of tables) n += Number((await sql.unsafe(`select count(*)::int as n from "${t}" where partner_id like $1`, [like]))[0]!.n);
    return n;
  };

  await wipe();

  return {
    sql,
    url,
    async company(suffix, o = {}) {
      const id = moneyId(suffix);
      await sql`insert into partners (id, name, mode, email, stopped)
        values (${id}, ${o.name ?? "ЛКМ тест " + id}, ${o.mode ?? "test"}, ${o.email === undefined ? id + "@example.test" : o.email}, ${o.stopped ?? false})`;
      return id;
    },
    async staff(partnerId, role = "admin") {
      own(partnerId);
      const r = await sql`insert into partner_staff (partner_id, email, role) values (${partnerId}, ${partnerId + "-" + role + "@example.test"}, ${role}) returning id`;
      return Number(r[0]!.id);
    },
    async pack(partnerId, o) {
      own(partnerId);
      const kind = o.kind ?? "test";
      const price = kind === "paid" ? (o.priceRub === undefined ? 120 : o.priceRub) : null;
      const r = await sql`insert into partner_limit_ledger (partner_id, kind, qty, price_rub, note, staff_id, created_at)
        values (${partnerId}, ${kind}, ${o.qty}, ${price}, ${o.note ?? null}, ${o.staffId ?? null}, ${at(o.at)}) returning id`;
      return Number(r[0]!.id);
    },
    async job(partnerId, jobSuffix, o = {}) {
      own(partnerId);
      const id = `${MONEY_PREFIX}job-${jobSuffix}`;
      const when = at(o.at);
      await sql`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, partner_ref, partner_speed, source_channel, created_by_staff_id, result, created_at)
        values (${id}, ${o.status ?? "queued"}, 'image/png', 1, ${partnerId}, ${o.ref ?? id}, 'online', 'api', ${o.staffId ?? null},
                ${o.resultJson === undefined ? null : sql.json(o.resultJson as never)}, ${when})`;
      return id;
    },
    async reserve(partnerId, jobId, when) {
      own(partnerId);
      const r = await sql`insert into partner_limit_ledger (partner_id, kind, qty, job_id, created_at) values (${partnerId}, 'reserve', -1, ${jobId}, ${at(when)}) returning id`;
      return Number(r[0]!.id);
    },
    async settle(partnerId, jobId, kind, when) {
      own(partnerId);
      const r = await sql`insert into partner_limit_ledger (partner_id, kind, qty, job_id, created_at)
        values (${partnerId}, ${kind}, ${kind === "refund" ? 1 : 0}, ${jobId}, ${at(when)}) returning id`;
      return Number(r[0]!.id);
    },
    async invoice(partnerId, o) {
      own(partnerId);
      const r = await sql`insert into partner_topup_requests (partner_id, staff_id, qty, unit_rub, sum_rub, status, created_at, closed_at)
        values (${partnerId}, ${o.staffId ?? null}, ${o.qty}, ${o.unitRub}, ${o.qty * o.unitRub}, ${o.status ?? "open"}, ${at(o.at)}, ${o.status === "done" ? at(o.at) : null})
        returning id`;
      return Number(r[0]!.id);
    },
    async balance(partnerId) {
      own(partnerId);
      return Number((await sql`select coalesce(sum(qty), 0)::int as n from partner_limit_ledger where partner_id = ${partnerId}`)[0]!.n);
    },
    leftovers,
    wipe,
    async close() {
      try {
        await wipe();
      } finally {
        await sql.end({ timeout: 5 }).catch(() => undefined);
        await lock.release().catch(() => undefined);
      }
    },
  };
}
