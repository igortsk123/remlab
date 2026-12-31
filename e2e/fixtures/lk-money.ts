// Общая подготовка денежных данных кабинета партнёра (Z3481, задача плана Астры №140, О10): тестовые остатки, счета и история с ЗАДАННЫМ итогом.
// Как устроено: данные описаны планом (`LK_MONEY_PLAN`: пакеты, задания, ручные корректировки, счета) для двух вымышленных компаний из `lk-roles.ts`;
// из плана ЧИСТОЙ функцией выводятся и строки журнала (`ledgerEvents`), и ожидаемый итог (`expectedMoney`) — один источник, расхождения нет.
// Без базы работают `validateCompanyMoney`, `ledgerEvents`, `expectedMoney`; с базой — `seedLkMoney` и `cleanupLkMoney`.
// Правила кабинета не придуманы, а взяты из схемы и кода: остаток = сумма ВСЕХ строк журнала `partner_limit_ledger`, «начислено» = пополнения и ручные «+» (`NACHISLENO`),
// остаток пакета = размер + строки с его `pack_id` (`PACKS`), срок пакета 12 месяцев, строка сгорания `expire` (`srok.ts`, миграция 084), счёт — `partner_topup_requests` (075).
// Безопасность: пишет только в пустую локальную тестовую базу (`assertSafeTestDb` из lk-roles), только для компаний с меткой `e2e-lk-`; убирает всё, что к ним относится.
// Порядок: `seedLkRoles` → `seedLkMoney`; уборка в обратном порядке — `cleanupLkMoney` ДО `cleanupLkRoles` (журнал и счета держат ссылку на компанию).

import type { Sql } from "postgres";
import { E2E_PARTNER_PREFIX, LK_COMPANIES, assertSafeTestDb, type LkCompanyKey, type LkRoleKey, type SeededLk } from "./lk-roles";

const HOUR = 3_600_000;
const DAY = 24 * HOUR;
/** До сгорания живого пакета с остатком должно быть больше этого (дней): иначе кабинет при чтении сам заведёт письмо «пакет сгорит» и итог поменяется (srok.ts, WARN_DAYS = 30). */
export const SAFE_DAYS_BEFORE_EXPIRY = 31;

export type PackKind = "test" | "paid" | "comp";
export type LedgerKind = PackKind | "adjust" | "reserve" | "charge" | "refund" | "expire";
export type JobOutcome = "charged" | "refunded" | "reserved";
export type InvoiceStatus = "open" | "done" | "cancelled";

/** Пакет (зачисление): `ageDays` — сколько дней назад зачислен. Срок сгорания — зачисление + 12 месяцев. */
export type PackDef = { key: string; kind: PackKind; qty: number; priceRub: number | null; ageDays: number };
/** `count` заданий подряд, с шагом в час назад от `ageHours`; все списываются из пакета `pack`. charged — резерв + списание, refunded — резерв + возврат, reserved — только резерв. */
export type JobDef = { key: string; pack: string; count: number; outcome: JobOutcome; ageHours: number; by: LkRoleKey };
/** Ручная корректировка владельцем («Корректировка» в журнале): qty ≠ 0, причина ≥ 3 знаков. */
export type AdjustDef = { qty: number; note: string; ageDays: number };
/** Счёт на пополнение. done — оплачен и привязан к пакету `pack` (тот же размер и цена); открытый у компании не больше одного. */
export type InvoiceDef = { key: string; qty: number; unitRub: number; status: InvoiceStatus; no: string; ageDays: number; pack?: string };
export type CompanyMoney = { packs: PackDef[]; jobs: JobDef[]; adjusts: AdjustDef[]; invoices: InvoiceDef[] };
export type LkMoneyPlan = Record<LkCompanyKey, CompanyMoney>;

/**
 * План по умолчанию. Итоги (считаются кодом, здесь для чтения):
 *  Альфа — остаток 23, начислено 168, в резерве 3, списано 101, возвращено 2, сгорело 40, оплачено на 18 000 ₽; 3 счёта (оплачен, открыт, снят);
 *    пакеты: старый (сгорел), пробный (весь потрачен), оплаченный (17 осталось), компенсация (4 осталось).
 *  Бета — остаток 14, начислено 20, в резерве 1, списано 5; 1 счёт (оплачен). Числа Беты нарочно другие: смешение компаний видно по первому же числу.
 */
export const LK_MONEY_PLAN: LkMoneyPlan = {
  alfa: {
    packs: [
      { key: "a-old", kind: "paid", qty: 100, priceRub: 120, ageDays: 400 },
      { key: "a-test", kind: "test", qty: 10, priceRub: null, ageDays: 60 },
      { key: "a-paid", kind: "paid", qty: 50, priceRub: 120, ageDays: 30 },
      { key: "a-comp", kind: "comp", qty: 5, priceRub: null, ageDays: 3 },
    ],
    jobs: [
      { key: "j-old", pack: "a-old", count: 60, outcome: "charged", ageHours: 24 * 390, by: "agent-full" },
      { key: "j-test", pack: "a-test", count: 10, outcome: "charged", ageHours: 24 * 50, by: "agent-try" },
      { key: "j-paid-1", pack: "a-paid", count: 30, outcome: "charged", ageHours: 48, by: "agent-full" },
      { key: "j-paid-2", pack: "a-paid", count: 2, outcome: "refunded", ageHours: 24, by: "agent-try" },
      { key: "j-paid-3", pack: "a-paid", count: 3, outcome: "reserved", ageHours: 0, by: "agent-full" },
      { key: "j-comp", pack: "a-comp", count: 1, outcome: "charged", ageHours: 5, by: "agent-full" },
    ],
    adjusts: [
      { qty: 3, note: "Ручное начисление владельцем (тест)", ageDays: 20 },
      { qty: -1, note: "Корректировка: ошибочное списание (тест)", ageDays: 10 },
    ],
    invoices: [
      { key: "inv-done", qty: 50, unitRub: 120, status: "done", no: "E2E-ALFA-0001", ageDays: 31, pack: "a-paid" },
      { key: "inv-cancel", qty: 20, unitRub: 125, status: "cancelled", no: "E2E-ALFA-0003", ageDays: 8 },
      { key: "inv-open", qty: 100, unitRub: 110, status: "open", no: "E2E-ALFA-0002", ageDays: 2 },
    ],
  },
  beta: {
    packs: [{ key: "b-paid", kind: "paid", qty: 20, priceRub: 150, ageDays: 10 }],
    jobs: [
      { key: "b-j1", pack: "b-paid", count: 5, outcome: "charged", ageHours: 48, by: "agent-full" },
      { key: "b-j2", pack: "b-paid", count: 1, outcome: "reserved", ageHours: 0, by: "agent-full" },
    ],
    adjusts: [],
    invoices: [{ key: "inv-done", qty: 20, unitRub: 150, status: "done", no: "E2E-BETA-0001", ageDays: 11, pack: "b-paid" }],
  },
};

/** Одна строка журнала, как она ляжет в `partner_limit_ledger`. `packKey` — пакет (его `pack_id`), `by` — чей вход (его `staff_id`). */
export type LedgerEvent = {
  seq: number;
  at: Date;
  kind: LedgerKind;
  qty: number;
  priceRub: number | null;
  packKey: string | null;
  jobId: string | null;
  note: string | null;
  by: LkRoleKey | null;
  expiresAt: Date | null;
};

/** Сгорание пакета: зачисление + 12 месяцев (как триггер 084). */
export function expiryOf(createdAt: Date): Date {
  const d = new Date(createdAt.getTime());
  d.setUTCMonth(d.getUTCMonth() + 12);
  return d;
}

/** Номер задания в журнале: уникален по всей базе (резерв — уникальный индекс по `job_id`), с меткой компании. */
export const jobIdOf = (companyId: string, jobKey: string, i: number): string => `${companyId}-${jobKey}-${i + 1}`;

/** Строки журнала по плану в порядке времени (при равном времени — в порядке записи: пакет раньше своих списаний, резерв раньше расчёта). */
export function ledgerEvents(c: CompanyMoney, companyId: string, now: Date): LedgerEvent[] {
  const ev: LedgerEvent[] = [];
  const add = (e: Omit<LedgerEvent, "seq">) => ev.push({ ...e, seq: ev.length });
  for (const p of c.packs) {
    const at = new Date(now.getTime() - p.ageDays * DAY);
    add({ at, kind: p.kind, qty: p.qty, priceRub: p.priceRub, packKey: p.key, jobId: null, note: null, by: null, expiresAt: expiryOf(at) });
  }
  for (const j of c.jobs) {
    for (let i = 0; i < j.count; i++) {
      const at = new Date(now.getTime() - (j.ageHours + i) * HOUR);
      const jobId = jobIdOf(companyId, j.key, i);
      add({ at, kind: "reserve", qty: -1, priceRub: null, packKey: j.pack, jobId, note: null, by: j.by, expiresAt: null });
      const settled = new Date(at.getTime() + 30 * 60_000);
      if (j.outcome === "charged") add({ at: settled, kind: "charge", qty: 0, priceRub: null, packKey: null, jobId, note: null, by: j.by, expiresAt: null });
      if (j.outcome === "refunded") add({ at: settled, kind: "refund", qty: 1, priceRub: null, packKey: j.pack, jobId, note: "не план", by: j.by, expiresAt: null });
    }
  }
  for (const a of c.adjusts) add({ at: new Date(now.getTime() - a.ageDays * DAY), kind: "adjust", qty: a.qty, priceRub: null, packKey: null, jobId: null, note: a.note, by: null, expiresAt: null });
  // сгорание: у пакета, чей срок вышел, остаток уходит строкой `expire` на весь остаток — как пишет кабинет (srok.ts → burnExpired)
  for (const p of c.packs) {
    const exp = expiryOf(new Date(now.getTime() - p.ageDays * DAY));
    if (exp.getTime() > now.getTime()) continue;
    const left = ev.filter((e) => e.packKey === p.key).reduce((s, e) => s + e.qty, 0);
    if (left > 0) add({ at: exp, kind: "expire", qty: -left, priceRub: null, packKey: p.key, jobId: null, note: `Сгорело ${left} (тест)`, by: null, expiresAt: null });
  }
  return ev.sort((x, y) => x.at.getTime() - y.at.getTime() || x.seq - y.seq);
}

export type MoneyTotals = {
  /** Остаток: сумма всех строк журнала. */
  remaining: number;
  /** «Начислено всего»: пополнения и ручные «+». */
  total: number;
  /** В резерве: принятые и ещё не рассчитанные задания. */
  reserved: number;
  charged: number;
  refunded: number;
  burned: number;
  /** Оплачено пакетами `paid`, ₽ (размер × цена). */
  paidRub: number;
  /** Строк в журнале (с нулевыми «списано»). */
  ledgerRows: number;
  byKind: Partial<Record<LedgerKind, number>>;
  /** Остаток каждого пакета по ключу: размер + строки с его `pack_id`. */
  packLeft: Record<string, number>;
  invoices: { open: number; done: number; cancelled: number; doneSumRub: number; openSumRub: number };
};

/** Ожидаемый итог — из тех же строк, что пойдут в базу. Кабинет на этих данных обязан показать ровно эти числа. */
export function expectedMoney(c: CompanyMoney, companyId: string, now: Date): MoneyTotals {
  const ev = ledgerEvents(c, companyId, now);
  const sum = (f: (e: LedgerEvent) => boolean, v: (e: LedgerEvent) => number = (e) => e.qty) => ev.filter(f).reduce((s, e) => s + v(e), 0);
  const byKind: Partial<Record<LedgerKind, number>> = {};
  for (const e of ev) byKind[e.kind] = (byKind[e.kind] ?? 0) + 1;
  const packLeft: Record<string, number> = {};
  for (const p of c.packs) packLeft[p.key] = sum((e) => e.packKey === p.key);
  const inv = (s: InvoiceStatus) => c.invoices.filter((i) => i.status === s);
  const rub = (l: InvoiceDef[]) => l.reduce((a, i) => a + i.qty * i.unitRub, 0);
  return {
    remaining: sum(() => true),
    total: sum((e) => e.kind === "test" || e.kind === "paid" || e.kind === "comp" || (e.kind === "adjust" && e.qty > 0)),
    reserved: c.jobs.filter((j) => j.outcome === "reserved").reduce((s, j) => s + j.count, 0),
    charged: c.jobs.filter((j) => j.outcome === "charged").reduce((s, j) => s + j.count, 0),
    refunded: c.jobs.filter((j) => j.outcome === "refunded").reduce((s, j) => s + j.count, 0),
    burned: 0 - sum((e) => e.kind === "expire"),
    paidRub: c.packs.filter((p) => p.kind === "paid").reduce((s, p) => s + p.qty * (p.priceRub ?? 0), 0),
    ledgerRows: ev.length,
    byKind,
    packLeft,
    invoices: { open: inv("open").length, done: inv("done").length, cancelled: inv("cancelled").length, doneSumRub: rub(inv("done")), openSumRub: rub(inv("open")) },
  };
}

/** Проверка плана до базы: ошибки списком (пусто — план годен). Ловит то, из-за чего база отказала бы или итог поплыл бы после первого чтения кабинета. */
export function validateCompanyMoney(c: CompanyMoney, now: Date): string[] {
  const err: string[] = [];
  const dup = (what: string, keys: string[]) => keys.forEach((k, i) => keys.indexOf(k) !== i && err.push(`${what}: ключ «${k}» повторяется`));
  const int = (n: number) => Number.isInteger(n);
  dup("пакеты", c.packs.map((p) => p.key));
  dup("задания", c.jobs.map((j) => j.key));
  dup("счета", c.invoices.map((i) => i.key));
  dup("счета (номер)", c.invoices.map((i) => i.no));
  const pack = new Map(c.packs.map((p) => [p.key, p]));
  for (const p of c.packs) {
    if (!int(p.qty) || p.qty < 1) err.push(`пакет ${p.key}: размер должен быть целым ≥ 1`);
    if (p.kind === "paid" && !(p.priceRub !== null && p.priceRub > 0)) err.push(`пакет ${p.key}: у оплаченного нужна цена > 0`);
    if (p.ageDays < 0) err.push(`пакет ${p.key}: возраст отрицательный`);
  }
  for (const j of c.jobs) {
    const p = pack.get(j.pack);
    if (!p) { err.push(`задания ${j.key}: нет пакета «${j.pack}»`); continue; }
    if (!int(j.count) || j.count < 1 || j.count > 500) err.push(`задания ${j.key}: count 1…500`);
    if (!int(j.ageHours) || j.ageHours < 0) err.push(`задания ${j.key}: ageHours целое ≥ 0`);
    if (j.outcome !== "reserved" && j.ageHours < 1) err.push(`задания ${j.key}: рассчитанному заданию нужен ageHours ≥ 1 (расчёт на 30 мин позже резерва)`);
    const created = now.getTime() - p.ageDays * DAY;
    const oldest = now.getTime() - (j.ageHours + j.count - 1) * HOUR;
    const newest = now.getTime() - j.ageHours * HOUR + 30 * 60_000;
    if (oldest < created) err.push(`задания ${j.key}: старше пакета ${p.key} (резерв до зачисления)`);
    if (newest > expiryOf(new Date(created)).getTime()) err.push(`задания ${j.key}: после сгорания пакета ${p.key}`);
  }
  for (const a of c.adjusts) {
    if (!int(a.qty) || a.qty === 0) err.push("корректировка: qty целое и не 0");
    if (a.note.trim().length < 3 || a.note.length > 200) err.push("корректировка: причина 3…200 знаков");
  }
  const events = ledgerEvents(c, "x", now);
  for (const p of c.packs) {
    const noExpire = events.filter((e) => e.packKey === p.key && e.kind !== "expire").reduce((s, e) => s + e.qty, 0);
    if (noExpire < 0) err.push(`пакет ${p.key}: списано больше размера (${noExpire})`);
    const exp = expiryOf(new Date(now.getTime() - p.ageDays * DAY));
    if (exp.getTime() > now.getTime() && noExpire > 0 && exp.getTime() - now.getTime() <= SAFE_DAYS_BEFORE_EXPIRY * DAY) {
      err.push(`пакет ${p.key}: до сгорания ≤ ${SAFE_DAYS_BEFORE_EXPIRY} дн. при остатке — кабинет сам заведёт письмо «пакет сгорит», итог поменяется`);
    }
  }
  if (c.invoices.filter((i) => i.status === "open").length > 1) err.push("счета: открытый у компании только один (уникальный индекс)");
  for (const i of c.invoices) {
    if (!int(i.qty) || i.qty < 1 || !int(i.unitRub) || i.unitRub < 1) err.push(`счёт ${i.key}: размер и цена — целые ≥ 1`);
    if (!i.no.trim()) err.push(`счёт ${i.key}: нужен номер`);
    if (i.status !== "open" && i.ageDays < 1) err.push(`счёт ${i.key}: закрытому нужен ageDays ≥ 1`);
    const p = i.pack ? pack.get(i.pack) : undefined;
    if (i.status === "done") {
      if (!p || p.kind !== "paid") err.push(`счёт ${i.key}: оплаченный привязан к оплаченному пакету`);
      else {
        if (p.qty !== i.qty || p.priceRub !== i.unitRub) err.push(`счёт ${i.key}: размер и цена не совпадают с пакетом ${p.key}`);
        if (i.ageDays < p.ageDays) err.push(`счёт ${i.key}: выставлен позже зачисления пакета`);
      }
    } else if (i.pack) err.push(`счёт ${i.key}: привязка к пакету только у оплаченного`);
  }
  return err;
}

export type SeededMoneyCompany = {
  partnerId: string;
  expected: MoneyTotals;
  /** Ключ пакета → его строка журнала и срок сгорания (ISO). */
  packs: Record<string, { ledgerId: number; expiresAt: string }>;
  /** Ключ счёта → его номер в таблице и номер счёта. */
  invoices: Record<string, { id: number; no: string }>;
};
export type SeededMoney = { now: Date; byCompany: Record<LkCompanyKey, SeededMoneyCompany> };

function ownIds(): string[] {
  const ids = Object.values(LK_COMPANIES).map((c) => c.id);
  if (!ids.every((id) => id.startsWith(E2E_PARTNER_PREFIX))) throw new Error("lk-money: id тестовой компании без метки e2e-lk- — отказ");
  return ids;
}

async function wipe(pg: Sql, ids: string[]): Promise<void> {
  await pg`delete from partner_limit_notice where partner_id = any(${ids})`;
  await pg`delete from partner_topup_requests where partner_id = any(${ids})`;
  await pg`delete from partner_limit_ledger where partner_id = any(${ids})`;
}

/**
 * Кладёт деньги по плану: пакеты, списания, корректировки, сгорание, счета. Идемпотентно: сначала убирает прежние деньги ТЕХ ЖЕ тестовых компаний, потом пишет заново
 * (итог после второго вызова тот же). Компании и сотрудники должны быть созданы `seedLkRoles` (`lk`). План проверяется до записи; всё пишется одной транзакцией.
 */
export async function seedLkMoney(pg: Sql, lk: SeededLk, opts: { plan?: LkMoneyPlan; now?: Date; env?: NodeJS.ProcessEnv } = {}): Promise<SeededMoney> {
  const env = opts.env ?? process.env;
  const plan = opts.plan ?? LK_MONEY_PLAN;
  const now = opts.now ?? new Date();
  assertSafeTestDb(env.TEST_DATABASE_URL, env);
  const keys = Object.keys(plan) as LkCompanyKey[];
  const problems = keys.flatMap((k) => validateCompanyMoney(plan[k], now).map((m) => `${k}: ${m}`));
  if (problems.length) throw new Error(`lk-money: план не годен — ${problems.join("; ")}`);
  const ids = ownIds();
  const exist = await pg`select id from partners where id = any(${ids})`;
  for (const k of keys) if (!exist.some((r) => r.id === LK_COMPANIES[k].id)) throw new Error(`lk-money: нет компании ${LK_COMPANIES[k].id} — сначала seedLkRoles`);

  const out = {} as Record<LkCompanyKey, SeededMoneyCompany>;
  await pg.begin(async (t) => {
    const tx = t as unknown as Sql;
    await wipe(tx, ids);
    for (const k of keys) {
      const c = plan[k];
      const partnerId = LK_COMPANIES[k].id;
      const packs: SeededMoneyCompany["packs"] = {};
      const packRow = new Map<string, number>();
      for (const e of ledgerEvents(c, partnerId, now)) {
        const staffId = e.by ? lk.get(k, e.by).staffId : null;
        // пакет для списания/возврата/сгорания — строкой пакета, записанной раньше (по времени пакет всегда раньше своих строк)
        const packId = e.packKey && !(e.kind === "test" || e.kind === "paid" || e.kind === "comp") ? (packRow.get(e.packKey) ?? null) : null;
        if (e.packKey && !(e.kind === "test" || e.kind === "paid" || e.kind === "comp") && packId === null) throw new Error(`lk-money: пакет ${e.packKey} не записан раньше своих строк`);
        const [r] = await tx`
          insert into partner_limit_ledger (partner_id, kind, qty, price_rub, job_id, note, created_at, expires_at, pack_id, staff_id)
          values (${partnerId}, ${e.kind}, ${e.qty}, ${e.priceRub}, ${e.jobId}, ${e.note}, ${e.at}, ${e.expiresAt}, ${packId}, ${staffId})
          returning id`;
        if (e.expiresAt && e.packKey) {
          packRow.set(e.packKey, Number(r!.id));
          packs[e.packKey] = { ledgerId: Number(r!.id), expiresAt: e.expiresAt.toISOString() };
        }
      }
      const invoices: SeededMoneyCompany["invoices"] = {};
      const adminId = lk.get(k, "admin").staffId;
      for (const i of c.invoices) {
        const at = new Date(now.getTime() - i.ageDays * DAY);
        const closed = i.status === "open" ? null : new Date(at.getTime() + 6 * HOUR);
        const day = (d: Date) => d.toISOString().slice(0, 10);
        const buyer = tx.json({ name: `${LK_COMPANIES[k].name} (тест)`, inn: `000000000${LK_COMPANIES[k].no}` });
        const [r] = await tx`
          insert into partner_topup_requests (partner_id, staff_id, qty, unit_rub, sum_rub, status, created_at, closed_at, invoice_no, invoice_date, buyer, paid_on, pay_no, topup_ledger_id)
          values (${partnerId}, ${adminId}, ${i.qty}, ${i.unitRub}, ${i.qty * i.unitRub}, ${i.status}, ${at}, ${closed}, ${i.no}, ${day(at)}, ${buyer},
                  ${i.status === "done" && closed ? day(closed) : null}, ${i.status === "done" ? i.no.replace("E2E-", "E2E-PP-") : null}, ${i.pack ? packs[i.pack]!.ledgerId : null})
          returning id`;
        invoices[i.key] = { id: Number(r!.id), no: i.no };
      }
      out[k] = { partnerId, expected: expectedMoney(c, partnerId, now), packs, invoices };
    }
  });
  return { now, byCompany: out };
}

/** Убирает ВСЁ денежное тестовых компаний (в том числе строки, которые кабинет дописал сам: сгорание, письма): журнал, счета, очередь писем. Компании и сотрудников не трогает — их убирает `cleanupLkRoles`. */
export async function cleanupLkMoney(pg: Sql, env: NodeJS.ProcessEnv = process.env): Promise<void> {
  assertSafeTestDb(env.TEST_DATABASE_URL, env);
  await wipe(pg, ownIds());
}
