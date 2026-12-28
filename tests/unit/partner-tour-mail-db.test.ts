import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z134 (владелец 28.12, TG 7309, ❓458): письмо «3D-тур закончится» за 14 и ещё раз за 3 суток, льготного срока нет; числа — lib/lk/usloviya.json.
// Настоящая Postgres (TEST_DATABASE_URL); письма — подмена отправителя.

const URL = process.env.TEST_DATABASE_URL;
const DAY = 86_400_000;
const P = "tmail-";

type Lib = { mail: typeof import("@/lib/partner-api/tour-mail"); limit: typeof import("@/lib/partner-api/limit"); cfg: typeof import("@/lib/lk/usloviya.json") };
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;
const sent: { to: string; subject: string; text: string }[] = [];
const ok = async (to: string, subject: string, text: string): Promise<boolean> => { sent.push({ to, subject, text }); return true; };

async function partner(id: string, o: { email?: string | null; stopped?: boolean; lowMail?: boolean } = {}): Promise<string> {
  await pg`insert into partners (id, name, email, stopped, low_mail) values (${id}, ${`Агентство ${id}`}, ${o.email === undefined ? `${id}@x.example` : o.email}, ${o.stopped ?? false}, ${o.lowMail ?? true})`;
  return id;
}
/** Задание партнёра, у которого тур закончится через `inDays` суток от `base`. */
async function job(pid: string, inDays: number, o: { status?: string; revoked?: boolean; base?: Date } = {}): Promise<string> {
  const id = `${P}${Math.random().toString(36).slice(2, 10)}${String(++n).padStart(4, "0")}`.slice(0, 22).padEnd(22, "x");
  const until = new Date((o.base ?? new Date()).getTime() + inDays * DAY).toISOString();
  await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, partner_ref, result_version, result_expires_at, partner_revoked_at)
    values (${id}, ${o.status ?? "done"}, 'image/png', 10, ${pid}, ${`ref-${n}`}, 1, ${until}, ${o.revoked ? pg`now()` : null})`;
  return id;
}
const queue = async (pid: string) => (await pg`select days, count(*)::int as n from partner_tour_notice where partner_id = ${pid} group by days order by days desc`).map((r) => [Number(r.days), Number(r.n)]);

describe("пороги письма о туре — чистые функции", () => {
  it("окно порога — (следующий порог, порог]; порядок и мусор в списке не мешают", async () => {
    const m = await import("@/lib/partner-api/tour-mail");
    expect(m.thresholds([14, 3])).toEqual([{ days: 14, lower: 3 }, { days: 3, lower: 0 }]);
    expect(m.thresholds([3, 14, 14, 0, -2, 2.5])).toEqual([{ days: 14, lower: 3 }, { days: 3, lower: 0 }]);
    expect(m.thresholds([30])).toEqual([{ days: 30, lower: 0 }]);
  });

  it("конфиг: 14 и 3 суток, срок оплаты счёта 10 рабочих дней — одни числа на письмо и счёт", async () => {
    const cfg = (await import("@/lib/lk/usloviya.json")).default;
    expect(cfg.turPismoZaDnej).toEqual([14, 3]);
    expect(cfg.oplataRabDnej).toBe(10);
  });

  it("текст: когда, у скольких планировок, как продлить; без «льготного» и внутренних слов", async () => {
    const m = await import("@/lib/partner-api/tour-mail");
    const t = m.tourMail("Дом", 14, 3, "2027-01-10T12:00:00Z");
    expect(t.subject).toBe("remont-lab: 3D-тур закончится через 14 суток");
    expect(t.text).toContain("10.01.2027");
    expect(t.text).toContain("у 3 планировок");
    expect(t.text).toContain("«Продлить тур»");
    expect(t.text).toContain("отсрочки нет");
    expect(m.tourMail("Дом", 3, 1, "2027-01-10T12:00:00Z").text).toContain("у 1 планировки");
    expect(t.text + t.subject).not.toMatch(/льготн|trial|job|outbox/i);
  });
});

describe.skipIf(!URL)("письма о конце 3D-тура (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.PARTNER_API = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = { mail: await import("@/lib/partner-api/tour-mail"), limit: await import("@/lib/partner-api/limit"), cfg: await import("@/lib/lk/usloviya.json") };
  }, TRIAL_DB_LOCK_WAIT_MS);

  beforeEach(async () => {
    sent.length = 0;
    await pg`delete from partner_tour_notice where partner_id like ${P + "%"}`;
    await pg`delete from trial_jobs where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  });

  afterAll(async () => {
    await pg?.end();
    await dbLock?.release();
  });

  it("в очередь попадает только готовое, не снятое, у действующего партнёра, и только в окне: 14 суток → «за 14», меньше 3 → только «за 3», дальше 14 — ничего", async () => {
    const a = await partner(`${P}a`);
    await job(a, 13.5); await job(a, 8);          // окно «за 14»
    await job(a, 2.5);                              // окно «за 3» (письма «за 14» этому заданию уже не будет)
    await job(a, 20); await job(a, 400);            // рано
    await job(a, -1);                               // срок уже вышел
    await job(a, 5, { status: "running" }); await job(a, 5, { revoked: true });
    const s = await partner(`${P}s`, { stopped: true });
    await job(s, 5);                                // остановленный продлевать не может — письмо ни к чему
    expect(await L.mail.queueTourNotices()).toBe(3);
    expect(await queue(a)).toEqual([[14, 2], [3, 1]]);
    expect(await queue(s)).toEqual([]);
    expect(await L.mail.queueTourNotices()).toBe(0);   // повтор ничего не добавляет
  });

  it("одно письмо на партнёра и порог (не по письму на планировку); второй запуск ничего не шлёт; «писать партнёру» выключено — письмо всё равно идёт", async () => {
    const a = await partner(`${P}b`, { lowMail: false });
    await job(a, 13); await job(a, 12); await job(a, 10);
    const r = await L.mail.flushTourMails(new Date(), ok);
    expect(r).toMatchObject({ queued: 3, sent: 1, noEmail: 0, off: 0 });
    expect(sent).toHaveLength(1);
    expect(sent[0]).toMatchObject({ to: `${P}b@x.example`, subject: "remont-lab: 3D-тур закончится через 14 суток" });
    expect(sent[0]!.text).toContain("у 3 планировок");
    expect(await pg`select mail_status from partner_tour_notice where partner_id = ${a}`).toEqual([{ mail_status: "sent" }, { mail_status: "sent" }, { mail_status: "sent" }]);
    expect(await L.mail.flushTourMails(new Date(), ok)).toMatchObject({ queued: 0, sent: 0 });
    expect(sent).toHaveLength(1);
  });

  it("второе письмо — когда до конца остаётся меньше 3 суток; первое не повторяется", async () => {
    const a = await partner(`${P}c`);
    const t0 = new Date();
    await job(a, 13, { base: t0 });
    await L.mail.flushTourMails(t0, ok);
    expect(sent.map((x) => x.subject)).toEqual(["remont-lab: 3D-тур закончится через 14 суток"]);
    await L.mail.flushTourMails(new Date(t0.getTime() + 5 * DAY), ok);      // осталось 8 суток — рано
    expect(sent).toHaveLength(1);
    await L.mail.flushTourMails(new Date(t0.getTime() + 10.5 * DAY), ok);   // осталось 2,5 суток
    expect(sent.map((x) => x.subject)).toEqual(["remont-lab: 3D-тур закончится через 14 суток", "remont-lab: 3D-тур закончится через 3 суток"]);
    await L.mail.flushTourMails(new Date(t0.getTime() + 12 * DAY), ok);
    expect(sent).toHaveLength(2);
    await L.mail.flushTourMails(new Date(t0.getTime() + 14 * DAY), ok);    // срок вышел — льготного срока нет, письма «после» нет
    expect(sent).toHaveLength(2);
  });

  it("продлили тур, пока письмо ждало, — письмо гасится (off); новый конец срока даёт новое письмо в свой срок", async () => {
    const a = await partner(`${P}d`);
    const t0 = new Date();
    const j = await job(a, 13, { base: t0 });
    expect(await L.mail.queueTourNotices(t0)).toBe(1);
    await pg`update trial_jobs set result_expires_at = result_expires_at + interval '365 days' where id = ${j}`;
    const r = await L.mail.flushTourMails(t0, ok);
    expect(r).toMatchObject({ sent: 0, off: 1 });
    expect(sent).toHaveLength(0);
    expect(await pg`select mail_status from partner_tour_notice where job_id = ${j}`).toEqual([{ mail_status: "off" }]);
    const later = new Date(t0.getTime() + (13 + 365 - 13) * DAY);          // до нового конца 13 суток
    await L.mail.flushTourMails(later, ok);
    expect(sent).toHaveLength(1);
  });

  it("письмо ждало в очереди, а срок за это время вышел — не шлём (льготного срока нет, предупреждать поздно)", async () => {
    const a = await partner(`${P}j`);
    const t0 = new Date();
    await job(a, 2.5, { base: t0 });
    expect(await L.mail.queueTourNotices(t0)).toBe(1);
    expect(await L.mail.flushTourMails(new Date(t0.getTime() + 3 * DAY), ok)).toMatchObject({ sent: 0, off: 1 });
    expect(sent).toHaveLength(0);
  });

  it("продлили тур настоящим extendTour (-1 планировка) — старое письмо гасится; остановленный не продлевает", async () => {
    const a = await partner(`${P}e`);
    await pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${a}, 'test', 5)`;
    const j = await job(a, 13);
    await L.mail.queueTourNotices();
    const ex = await L.limit.extendTour(a, j);
    expect(ex).toMatchObject({ ok: true, days: 365 });
    expect(await L.mail.flushTourMails(new Date(), ok)).toMatchObject({ sent: 0, off: 1 });
    await pg`update partners set stopped = true where id = ${a}`;
    const j2 = await job(a, 13);
    expect(await L.limit.extendTour(a, j2)).toEqual({ ok: false, error: "stopped" });
  });

  it("нет почты — no_email, остановили партнёра до отправки — off; сбой отправки — повтор 1, 5, 15, 60 мин, потом failed", async () => {
    const a = await partner(`${P}f`, { email: null });
    await job(a, 10);
    expect(await L.mail.flushTourMails(new Date(), ok)).toMatchObject({ sent: 0, noEmail: 1 });
    const b = await partner(`${P}g`);
    await job(b, 10);
    await L.mail.queueTourNotices();
    await pg`update partners set stopped = true where id = ${b}`;
    expect(await L.mail.flushTourMails(new Date(), ok)).toMatchObject({ sent: 0, off: 1 });
    const c = await partner(`${P}h`);
    await job(c, 10);
    const bad = async (): Promise<boolean> => false;
    let now = new Date();
    const seen: string[] = [];
    for (let i = 0; i < 6; i++) {
      const r = await L.mail.flushTourMails(now, bad);
      seen.push(r.retried ? "retry" : r.failed ? "failed" : "-");
      now = new Date(now.getTime() + 61 * 60_000);
    }
    expect(seen).toEqual(["retry", "retry", "retry", "retry", "failed", "-"]);
    expect(sent).toHaveLength(0);
  });

  it("выключен API партнёров (PARTNER_API не 1) — ни очереди, ни писем", async () => {
    const a = await partner(`${P}i`);
    await job(a, 10);
    expect(await L.mail.flushTourMails(new Date(), ok, { PARTNER_API: "0" })).toEqual({ queued: 0, sent: 0, retried: 0, failed: 0, noEmail: 0, off: 0 });
    expect(await queue(a)).toEqual([]);
  });
});
