import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { daysLeft, paceEvent } from "@/lib/partner-api/pace";
import { SUB_TERMS } from "@/lib/subscription/terms";

// Z134 п. 9 Приложения № 2: уведомления об остатке «по темпу» вместо «15 %». Темп — расход за последние 30 дней в сутки; письмо, когда остатка хватит
// менее чем на 14 суток и менее чем на 3 суток; ноль — «исчерпан»; не больше 3 писем в календарный месяц (лицензионный договор, Приложение № 2, п. 9); выключено — писем нет; темп 0 — писем нет.

describe("paceEvent: переходы порогов (чистая функция)", () => {
  it("темп 0 (нет расхода) — писем нет, сколько бы ни осталось; остаток растёт — тоже нет", () => {
    expect(paceEvent(5, 4, 0)).toBeNull();
    expect(daysLeft(5, 0)).toBe(Number.POSITIVE_INFINITY);
    expect(paceEvent(3, 5, 1)).toBeNull();
  });

  it("14 суток: ровно 14 — ещё не «менее», ниже — письмо один раз на переходе", () => {
    // темп 1 в сутки: 15 → 14 (ровно 14 суток, не менее), 14 → 13 (13 суток — «менее чем на 14»)
    expect(paceEvent(15, 14, 1)).toBeNull();
    expect(paceEvent(14, 13, 1)).toEqual({ threshold: 14, perDay: 1 });
    expect(paceEvent(13, 12, 1)).toBeNull();                       // уже ниже — второго нет
  });

  it("3 суток и «через оба порога сразу» — один, более строгий; ноль — не здесь («исчерпан» отдельно)", () => {
    expect(paceEvent(3, 2, 1)).toEqual({ threshold: 3, perDay: 1 });
    expect(paceEvent(4, 3, 1)).toBeNull();                         // ровно 3 суток — не менее
    expect(paceEvent(20, 2, 1)).toEqual({ threshold: 3, perDay: 1 });
    expect(paceEvent(1, 0, 1)).toBeNull();
  });

  it("константы — те же, что в договоре (одно место: SUB_TERMS)", () => {
    expect([SUB_TERMS.lowDays, SUB_TERMS.criticalDays, SUB_TERMS.paceWindowDays, SUB_TERMS.mailsPerMonth]).toEqual([14, 3, 30, 3]);
  });
});

const URL = process.env.TEST_DATABASE_URL;
const P = "pace-";
type Lib = { limit: typeof import("@/lib/partner-api/limit"); mail: typeof import("@/lib/partner-api/limit-mail"); db: typeof import("@/lib/db") };
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;

async function partner(id: string, o: { size: number; email?: string | null; lowMail?: boolean }) {
  await pg`insert into partners (id, name, mode, email, low_mail) values (${P + id}, ${P + id}, 'live', ${o.email === undefined ? `${P}${id}@x.test` : o.email}, ${o.lowMail ?? true})`;
  await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${P + id}, 'paid', ${o.size}, 120)`;
  return P + id;
}
const reserve = (id: string, job: string) => L.db.db().transaction((tx) => L.limit.reserve(tx, id, job));
const events = async (id: string) => (await pg`select type, payload from partner_webhook_outbox where partner_id = ${id} order by id`).map((r) => [r.type, r.payload.thresholdDays ?? null, r.payload.remaining]);
const flush = async (sent: string[], now = new Date(Date.now() + 1000)) => {
  await L.mail.flushPartnerMails(now, async (to, subject) => { if (to.startsWith(P)) sent.push(subject); return true; }, { PARTNER_API: "1" });
};

describe.skipIf(!URL)("уведомления об остатке по темпу (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.PARTNER_API = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 4, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = { limit: await import("@/lib/partner-api/limit"), mail: await import("@/lib/partner-api/limit-mail"), db: await import("@/lib/db") };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_webhook_outbox where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("пакет 30, расход подряд: «менее 14 суток» на 21-й (остаток 9), «менее 3 суток» на 28-й (остаток 2), «исчерпан» на 30-й; по одному", async () => {
    const id = await partner("a", { size: 30 });
    for (let k = 1; k <= 30; k++) await reserve(id, `a${k}`);
    expect(await events(id)).toEqual([["limit.low", 14, 9], ["limit.low", 3, 2], ["limit.exhausted", null, 0]]);
  });

  it("большой остаток при малом расходе — тихо: пакет 1000, 5 генераций — писем нет (темп мал, хватит на годы)", async () => {
    const id = await partner("b", { size: 1000 });
    for (let k = 1; k <= 5; k++) await reserve(id, `b${k}`);
    expect(await events(id)).toEqual([]);
  });

  it("не больше 3 писем в календарный месяц: четвёртое не уходит (off), в следующем месяце — снова", async () => {
    const id = await partner("c", { size: 30 });
    const ins = (ev: string, type: string, at: string) => pg`insert into partner_webhook_outbox (event_id, partner_id, type, payload, mail_status, created_at)
      values (${ev}, ${id}, ${type}, ${pg.json({ remaining: 3, lastTopup: 30, thresholdDays: 14, perDay: 1 })}, 'pending', ${at}::timestamptz)`;
    await ins("pace-c1", "limit.low", "2027-03-03T10:00:00+03:00");
    await ins("pace-c2", "limit.low", "2027-03-10T10:00:00+03:00");
    await ins("pace-c3", "limit.exhausted", "2027-03-20T10:00:00+03:00");
    await ins("pace-c5", "limit.low", "2027-03-25T10:00:00+03:00");
    await ins("pace-c4", "limit.low", "2027-04-02T10:00:00+03:00");
    const sent: string[] = [];
    await flush(sent);
    expect(sent).toHaveLength(4);                                    // три в марте и один в апреле; четвёртое мартовское не ушло
    const st = await pg`select event_id, mail_status from partner_webhook_outbox where partner_id = ${id} order by event_id`;
    expect(st.map((r) => [r.event_id, r.mail_status])).toEqual([["pace-c1", "sent"], ["pace-c2", "sent"], ["pace-c3", "sent"], ["pace-c4", "sent"], ["pace-c5", "off"]]);
    expect(sent[0]).toContain("хватит менее чем на 14 дн.");
  });

  it("уже отправленные в этом месяце считаются: три письма до сегодняшнего запуска — новое не уходит", async () => {
    const id = await partner("d", { size: 30 });
    const m = "2027-05";
    await pg`insert into partner_webhook_outbox (event_id, partner_id, type, payload, mail_status, created_at) values
      ('pace-d1', ${id}, 'limit.low', '{}', 'sent', ${m + "-02T10:00:00+03:00"}::timestamptz), ('pace-d2', ${id}, 'limit.exhausted', '{}', 'sent', ${m + "-05T10:00:00+03:00"}::timestamptz), ('pace-d0', ${id}, 'limit.low', '{}', 'sent', ${m + "-04T10:00:00+03:00"}::timestamptz),
      ('pace-d3', ${id}, 'limit.low', ${pg.json({ remaining: 1, lastTopup: 30, thresholdDays: 3, perDay: 2 })}, 'pending', ${m + "-09T10:00:00+03:00"}::timestamptz)`;
    const sent: string[] = [];
    await flush(sent);
    expect(sent).toHaveLength(0);
    expect((await pg`select mail_status from partner_webhook_outbox where event_id = 'pace-d3'`)[0]!.mail_status).toBe("off");
  });

  it("переключатель «уведомления» выключен — писем нет вовсе (ни «мало», ни «исчерпан»); включён — идут", async () => {
    const off = await partner("e", { size: 30, lowMail: false });
    const on = await partner("f", { size: 30 });
    for (let k = 1; k <= 30; k++) { await reserve(off, `e${k}`); await reserve(on, `f${k}`); }
    const sent: string[] = [];
    await flush(sent);
    expect(sent).toHaveLength(3);                                    // у «f»: «14 суток», «3 суток» и «исчерпан» — три за месяц (договор: не более 3); у «e» — ни одного
    expect((await pg`select type, mail_status from partner_webhook_outbox where partner_id = ${on} order by id`).map((r) => [r.type, r.mail_status])).toEqual([["limit.low", "sent"], ["limit.low", "sent"], ["limit.exhausted", "sent"]]);
    expect((await pg`select distinct mail_status from partner_webhook_outbox where partner_id = ${off}`).map((r) => r.mail_status)).toEqual(["off"]);
  });
});
