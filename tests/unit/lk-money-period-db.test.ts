import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z4013 (план Астры №961): «переход дня и месяца» в деньгах кабинета даёт ОДИН правильный результат — на настоящей Postgres. Только при TEST_DATABASE_URL (только ПУСТАЯ база).
// Граница суток и месяца — полночь по Москве (UTC+3 круглый год, перехода часов нет). Строка журнала, поставленная ровно на границу, обязана оказаться ровно в ОДНИХ сутках и в ОДНОМ месяце
// во всех четырёх местах, которые их считают: месяцы журнала (`lib/lk/ledger.ts`), отчёт за период (`lib/lk/otchet.ts`), «принято за сутки» приёма (`daySpent` + `mskDayStart`) и «сегодня»
// (`todayMsk`, `moscowToday`). Ожидаемые дни и месяцы выписаны ниже ВРУЧНУЮ (не выводом кода) и сверены с самой базой, чтобы таблица сама не ошибалась.

const URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const P = "lkmp-";

/** Граничные моменты (UTC) → сутки, месяц и начало этих суток (полночь по Москве, UTC) ожидаемые. Пары «за миллисекунду до» и «ровно в» полночь по Москве. */
const BOUNDS = [
  { utc: "2026-12-31T20:59:59.999Z", day: "2026-12-31", month: "2026-12", start: "2026-12-30T21:00:00.000Z", hm: "23:59" },
  { utc: "2026-12-31T21:00:00.000Z", day: "2027-01-01", month: "2027-01", start: "2026-12-31T21:00:00.000Z", hm: "00:00" },
  { utc: "2027-01-31T20:59:59.999Z", day: "2027-01-31", month: "2027-01", start: "2027-01-30T21:00:00.000Z", hm: "23:59" },
  { utc: "2027-01-31T21:00:00.000Z", day: "2027-02-01", month: "2027-02", start: "2027-01-31T21:00:00.000Z", hm: "00:00" },
  { utc: "2027-02-28T20:59:59.999Z", day: "2027-02-28", month: "2027-02", start: "2027-02-27T21:00:00.000Z", hm: "23:59" },
  { utc: "2027-02-28T21:00:00.000Z", day: "2027-03-01", month: "2027-03", start: "2027-02-28T21:00:00.000Z", hm: "00:00" },   // невисокосный февраль: 28 → 1 марта
  { utc: "2028-02-28T21:00:00.000Z", day: "2028-02-29", month: "2028-02", start: "2028-02-28T21:00:00.000Z", hm: "00:00" },   // високосный: 29 февраля есть
  { utc: "2028-02-29T20:59:59.999Z", day: "2028-02-29", month: "2028-02", start: "2028-02-28T21:00:00.000Z", hm: "23:59" },
  { utc: "2028-02-29T21:00:00.000Z", day: "2028-03-01", month: "2028-03", start: "2028-02-29T21:00:00.000Z", hm: "00:00" },
  { utc: "2027-03-27T21:00:00.000Z", day: "2027-03-28", month: "2027-03", start: "2027-03-27T21:00:00.000Z", hm: "00:00" },   // в Лондоне в эту ночь переводят часы, в Москве — нет
  { utc: "2027-10-30T21:00:00.000Z", day: "2027-10-31", month: "2027-10", start: "2027-10-30T21:00:00.000Z", hm: "00:00" },   // и осенью (конец лондонского летнего времени)
] as const;
const DAYS = [...new Set(BOUNDS.map((b) => b.day))];
const MONTHS_EXPECTED = [...new Set(BOUNDS.map((b) => b.month))];
const OPENING = "2026-11-15T09:00:00.000Z";   // пополнение до всех границ: остаток «после строки» считается от него
const SIZE = 100;

type Lib = {
  ledger: typeof import("@/lib/lk/ledger");
  otchet: typeof import("@/lib/lk/otchet");
  limit: typeof import("@/lib/partner-api/limit");
  nach: typeof import("@/lib/admin/nachisleniya");
  cal: typeof import("@/lib/subscription/calendar");
  view: typeof import("@/lib/lk/ledger-view");
  dbm: typeof import("@/lib/db");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;

async function partner(): Promise<string> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode) values (${id}, ${"Период"}, 'live')`;
  return id;
}

async function job(partnerId: string): Promise<string> {
  const id = `${P}${Math.random().toString(36).slice(2, 12)}${String(++n).padStart(5, "0")}`.slice(0, 22).padEnd(22, "x");
  await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, partner_ref, partner_office) values (${id}, 'done', 'image/png', 10, ${partnerId}, ${`ref-${n}`}, ${"of-1"})`;
  return id;
}

/** Пополнение (ранее всех границ) и на каждый граничный момент: резерв + его расчёт (charge, ноль) и отдельное продление тура — то, что считают журнал, отчёт и «за сутки». Возвращает номера строк журнала по моменту. */
async function fill(partnerId: string): Promise<Map<string, { reserve: number; extend: number }> & { opening: number }> {
  const [o] = await pg`insert into partner_limit_ledger (partner_id, kind, qty, created_at, expires_at) values (${partnerId}, 'test', ${SIZE}, ${OPENING}::timestamptz, '2099-01-01'::timestamptz) returning id`;
  const ids = Object.assign(new Map<string, { reserve: number; extend: number }>(), { opening: Number(o!.id) });
  for (const b of BOUNDS) {
    const j1 = await job(partnerId);
    const j2 = await job(partnerId);
    const [r] = await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id, created_at) values (${partnerId}, 'reserve', -1, ${j1}, ${b.utc}::timestamptz) returning id`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id, created_at) values (${partnerId}, 'charge', 0, ${j1}, ${b.utc}::timestamptz)`;
    const [e] = await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id, created_at) values (${partnerId}, 'extend', -1, ${j2}, ${b.utc}::timestamptz) returning id`;
    ids.set(b.utc, { reserve: Number(r!.id), extend: Number(e!.id) });
  }
  return ids;
}

describe("граница суток и месяца: таблица ожидаемого (без базы)", () => {
  it("11 моментов, по одному на каждую сторону границы; сутки и месяц согласованы (месяц — начало суток)", () => {
    expect(BOUNDS).toHaveLength(11);
    for (const b of BOUNDS) {
      expect(b.day.slice(0, 7), b.utc).toBe(b.month);
      expect(new Date(b.start).getTime() + 3 * 3_600_000 - Date.parse(`${b.day}T00:00:00.000Z`), `полночь по Москве = 21:00 UTC предыдущих суток: ${b.utc}`).toBe(0);
      const t = Date.parse(b.utc);
      expect(t >= Date.parse(b.start) && t < Date.parse(b.start) + 86_400_000, `момент внутри своих суток: ${b.utc}`).toBe(true);
    }
  });
});

describe.skipIf(!URL)("деньги кабинета: переход дня и месяца по Москве (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = OWN;
    process.env.PARTNER_API = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      ledger: await import("@/lib/lk/ledger"),
      otchet: await import("@/lib/lk/otchet"),
      limit: await import("@/lib/partner-api/limit"),
      nach: await import("@/lib/admin/nachisleniya"),
      cal: await import("@/lib/subscription/calendar"),
      view: await import("@/lib/lk/ledger-view"),
      dbm: await import("@/lib/db"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from trial_jobs where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("сама база согласна с таблицей ожидаемого: сутки и месяц по Москве у каждого граничного момента — как выписано руками", async () => {
    for (const b of BOUNDS) {
      const [r] = await pg`select to_char(${b.utc}::timestamptz at time zone 'Europe/Moscow', 'YYYY-MM-DD') as d, to_char(${b.utc}::timestamptz at time zone 'Europe/Moscow', 'YYYY-MM') as m,
        to_char(${b.utc}::timestamptz at time zone 'Europe/Moscow', 'HH24:MI') as hm`;
      expect([b.utc, r!.d, r!.m, r!.hm]).toEqual([b.utc, b.day, b.month, b.hm]);
    }
  });

  it("журнал: каждая строка — ровно в одном месяце; список месяцев без повторов и без лишних; в выбранном месяце ровно его строки, а «до» и «после» границы — в соседних", async () => {
    const a = await partner();
    const ids = await fill(a);
    const all = await L.ledger.ledgerOf(a, { filter: "all", month: "", limit: 500 });
    expect(all.total).toBe(1 + BOUNDS.length * 2);                                          // пополнение + резерв и продление на каждый момент (charge в журнал не выводится)
    expect(all.months).toEqual([...new Set(["2026-11", ...MONTHS_EXPECTED])].sort().reverse());
    const seen: number[] = [];
    for (const m of all.months) {
      const got = await L.ledger.ledgerOf(a, { filter: "all", month: m, limit: 500 });
      const want = BOUNDS.filter((b) => b.month === m).flatMap((b) => [ids.get(b.utc)!.reserve, ids.get(b.utc)!.extend]);
      if (m === "2026-11") want.push(ids.opening);
      expect(got.rows.map((r) => r.id).sort((x, y) => x - y), `месяц ${m}`).toEqual(want.sort((x, y) => x - y));
      seen.push(...got.rows.map((r) => r.id));
    }
    expect(seen.length, "каждая строка — в одном месяце, ни в двух, ни в нуле").toBe(all.total);
    expect(new Set(seen).size).toBe(all.total);
  });

  it("журнал: остаток «после строки» не зависит от выбранного месяца и сходится с остатком; время строки — то, что записано", async () => {
    const a = await partner();
    const ids = await fill(a);
    const all = await L.ledger.ledgerOf(a, { filter: "all", month: "", limit: 500 });
    expect(all.balance).toBe(SIZE - BOUNDS.length * 2);
    const byId = new Map(all.rows.map((r) => [r.id, r]));
    expect(all.rows[0]!.balance, "самая новая строка: остаток = остаток на экране «Лимит»").toBe(all.balance);
    for (const m of ["2027-01", "2027-02"]) {
      const got = await L.ledger.ledgerOf(a, { filter: "all", month: m, limit: 500 });
      expect(got.balance, `остаток не зависит от месяца ${m}`).toBe(all.balance);
      for (const r of got.rows) expect([m, r.id, r.balance]).toEqual([m, r.id, byId.get(r.id)!.balance]);
    }
    for (const b of BOUNDS) {
      const r = byId.get(ids.get(b.utc)!.reserve)!;
      expect(r.at, b.utc).toBe(b.utc.replace(/\.\d{3}Z$/, "Z"));   // секунды без долей; сама граница сутки не меняет
      expect(L.view.whenMsk(r.at), `подпись времени по Москве: ${b.utc}`).toMatch(new RegExp(`^${Number(b.day.slice(8))} \\S+, ${b.hm}$`));
    }
  });

  it("отчёт за период: граничный момент попадает ровно в одни сутки, границы «с» и «по» включительно, соседние сутки пусты", async () => {
    const a = await partner();
    await fill(a);
    let total = 0;
    for (const day of DAYS) {
      const want = BOUNDS.filter((b) => b.day === day).length;
      const r = await L.otchet.lkReport(a, day, day);
      expect([day, r.totalPlans, r.totalExtends]).toEqual([day, want, want]);
      total += r.totalPlans;
    }
    expect(total).toBe(BOUNDS.length);
    const wide = await L.otchet.lkReport(a, "2026-12-30", "2028-03-02");
    expect([wide.totalPlans, wide.totalExtends]).toEqual([BOUNDS.length, BOUNDS.length]);
    const pair = await L.otchet.lkReport(a, "2026-12-31", "2027-01-01");
    expect([pair.totalPlans, pair.totalExtends], "31 декабря и 1 января — по одному моменту с каждой стороны полуночи").toEqual([2, 2]);
    const empty = await L.otchet.lkReport(a, "2027-01-02", "2027-01-30");
    expect([empty.totalPlans, empty.totalExtends]).toEqual([0, 0]);
  });

  it("«принято за сутки» (приём): считает сутки по Москве, полуоткрытый отрезок [полночь, следующая полночь); начало суток — полночь по Москве", async () => {
    const a = await partner();
    await fill(a);
    const tx = L.dbm.db();
    for (const b of BOUNDS) {
      const at = new Date(b.utc);
      const s = await L.limit.daySpent(tx, a, at);
      expect([b.utc, s.used, s.dayStart.toISOString()]).toEqual([b.utc, BOUNDS.filter((x) => x.day === b.day).length, b.start]);
      expect(L.limit.mskDayStart(at).toISOString(), `mskDayStart ${b.utc}`).toBe(b.start);
    }
    // ровно полночь: строка в 00:00:00.000 уже следующих суток, за миллисекунду до — ещё вчерашних
    const before = await L.limit.daySpent(tx, a, new Date("2026-12-31T20:59:59.999Z"));
    const after = await L.limit.daySpent(tx, a, new Date("2026-12-31T21:00:00.000Z"));
    expect([before.used, after.used, before.dayStart.toISOString(), after.dayStart.toISOString()]).toEqual([1, 1, "2026-12-30T21:00:00.000Z", "2026-12-31T21:00:00.000Z"]);
  });

  it("«сегодня» по Москве: todayMsk и moscowToday в каждой граничной точке — те же сутки, что в таблице и в базе", async () => {
    for (const b of BOUNDS) {
      const at = new Date(b.utc);
      expect([b.utc, L.nach.todayMsk(at), L.cal.moscowToday(at)]).toEqual([b.utc, b.day, b.day]);
    }
  });
});
