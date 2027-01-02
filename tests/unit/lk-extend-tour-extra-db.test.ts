import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z4464 (доделка к Z4056, план Астры №69, О5; ДЕНЬГИ). Два места продления тура, которые тест Z4056 (`lk-money-extend-db`) не закрывал:
//  a3 — проверка «компания остановлена» ВНУТРИ `extendTour` (маршрут отказывает раньше, охранником, поэтому через маршрут она не видна): остановленная компания не продлевает,
//       ничего не списывается, срок не двигается, сообщений нет; компания снова в работе — то же продление проходит и списывает ровно одну планировку;
//  a9 — сообщения «мало» и «исчерпан» после продления: какая строка ложится в очередь сообщений (тип, остаток, порог, статус письма «ждёт»), что уходит письмом (тема и текст),
//       когда сообщения НЕТ (темп нулевой, остаток большой, уведомления выключены, отказ, повтор).
// Правило владельца TG 2000: единица пакета — законченная планировка; продление тура — ровно одна единица за подтверждённое продление; ошибка и повтор — ноль.
// На НАСТОЯЩЕЙ Postgres (схема db/init, своя пустая база), без подстановок. Только при TEST_DATABASE_URL. Только тест: код lib и app не меняется.

const URL = process.env.TEST_DATABASE_URL;
const OWN = "m".repeat(40);
const P = "lkmx-";

type Lib = {
  ext: typeof import("@/app/api/lk/plans/[id]/extend/route");
  lk: typeof import("@/lib/lk/session");
  limit: typeof import("@/lib/partner-api/limit");
  mail: typeof import("@/lib/partner-api/limit-mail");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;

// адреса по порядку, не случайные: случайные иногда совпадают и делят счётчик частоты входа
let ipSeq = 0;
const ip = () => `198.53.${1 + Math.floor(ipSeq / 250) % 250}.${1 + (ipSeq++ % 250)}`;
const ctx = (id: string) => ({ params: Promise.resolve({ id }) });
const lkExtend = (cookie: string, id: string, body: unknown) =>
  L.ext.POST(new Request(`https://x.test/api/lk/plans/${id}/extend`, {
    method: "POST", headers: { "content-type": "application/json", "x-forwarded-for": ip(), cookie }, body: JSON.stringify(body),
  }), ctx(id));

type Made = { id: string; cookie: string; staff: number; email: string; name: string };
/** Партнёр с пакетом `size` (0 — без пакета) и администратором; `pace` — сколько планировок он принял за последние 30 дней (строки «резерв», они и задают темп); остаток = size − pace. */
async function make(label: string, o: { size: number; pace?: number; stopped?: boolean; lowMail?: boolean }): Promise<Made> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  const email = `${id}@lkmx-test.example`;
  const name = `Тест ${label}`;
  await pg`insert into partners (id, name, mode, email, stopped, low_mail) values (${id}, ${name}, 'live', ${email}, ${o.stopped ?? false}, ${o.lowMail ?? true})`;
  if (o.size > 0) await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${id}, 'paid', ${o.size}, 130)`;
  for (let i = 0; i < (o.pace ?? 0); i++) await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${id}, 'reserve', -1, ${`${id}-r${i}`})`;
  const [s] = await pg`insert into partner_staff (partner_id, email, role) values (${id}, ${email}, 'admin') returning id`;
  return { id, email, name, staff: Number(s!.id), cookie: `${L.lk.LK_COOKIE}=${L.lk.signLkToken(Number(s!.id), Date.now())!}` };
}

/** Готовое задание: срок тура — через `days` дней от сейчас. `until` — срок, который человек видит на экране. */
async function job(partner: string, days = 100): Promise<{ id: string; until: string }> {
  const id = `${P}${Math.random().toString(36).slice(2, 12)}${String(++n).padStart(5, "0")}`.slice(0, 22).padEnd(22, "x");
  const [r] = await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, partner_ref, created_at, result_expires_at, expires_at)
    values (${id}, 'done', 'image/png', 10, ${partner}, ${`ref-${n}`}, now() - interval '65 days', now() + ${days + " days"}::interval, now() + ${days + " days"}::interval)
    returning to_char(result_expires_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as until`;
  return { id, until: r!.until as string };
}
const balance = async (id: string) => Number((await pg`select coalesce(sum(qty), 0)::int as n from partner_limit_ledger where partner_id = ${id}`)[0]!.n);
const extendRows = async (id: string) => pg`select qty::int as qty, job_id, staff_id from partner_limit_ledger where partner_id = ${id} and kind = 'extend' order by id`;
const untilOf = async (jobId: string) => (await pg`select to_char(result_expires_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as r from trial_jobs where id = ${jobId}`)[0]!.r as string;
type Ev = { type: string; payload: { remaining?: number; lastTopup?: number; thresholdDays?: number; perDay?: number | string }; mail_status: string | null };
const events = async (id: string) => (await pg`select type, payload, mail_status from partner_webhook_outbox where partner_id = ${id} order by id`) as unknown as Ev[];
/** Письма, которые ушли бы сейчас (почта подставлена: записываем, кому, тему и текст). */
type Sent = { to: string; subject: string; text: string };
const flush = async (): Promise<{ sent: Sent[]; res: Awaited<ReturnType<Lib["mail"]["flushPartnerMails"]>> }> => {
  const sent: Sent[] = [];
  const res = await L.mail.flushPartnerMails(new Date(Date.now() + 1000), async (to, subject, text) => { if (to.startsWith(P)) sent.push({ to, subject, text }); return true; }, { PARTNER_API: "1" });
  return { sent, res };
};

describe.skipIf(!URL)("Z4464 №69: остановленная компания и сообщения «мало»/«исчерпан» при продлении тура (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = OWN;
    process.env.PARTNER_API = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 8, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      ext: await import("@/app/api/lk/plans/[id]/extend/route"),
      lk: await import("@/lib/lk/session"),
      limit: await import("@/lib/partner-api/limit"),
      mail: await import("@/lib/partner-api/limit-mail"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_webhook_outbox where partner_id like ${P + "%"}`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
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

  // ─── a3: остановленная компания ───────────────────────────────────────────────

  it("a3: extendTour сам отказывает остановленной компании («stopped»): с автором и без, со сроком и без — журнал, срок, остаток и сообщения не тронуты, и при повторе", async () => {
    const a = await make("Остановлена", { size: 5, stopped: true });
    const j = await job(a.id, 100);
    for (let i = 0; i < 2; i++) {
      expect(await L.limit.extendTour(a.id, j.id, j.until, undefined, a.staff), `со сроком и автором, раз ${i + 1}`).toEqual({ ok: false, error: "stopped" });
      expect(await L.limit.extendTour(a.id, j.id, j.until), `со сроком, без автора, раз ${i + 1}`).toEqual({ ok: false, error: "stopped" });
      expect(await L.limit.extendTour(a.id, j.id), `без срока, раз ${i + 1}`).toEqual({ ok: false, error: "stopped" });
    }
    expect(await balance(a.id)).toBe(5);
    expect(await extendRows(a.id)).toHaveLength(0);
    expect(await untilOf(j.id)).toBe(j.until);
    expect(await events(a.id)).toEqual([]);
  });

  it("a3: остановленная компания с ПУСТЫМ пакетом — всё равно «stopped», а не «limit_exhausted»: проверка остановки идёт раньше проверки остатка", async () => {
    const a = await make("Остановлена без пакета", { size: 0, stopped: true });
    const j = await job(a.id, 100);
    expect(await L.limit.extendTour(a.id, j.id, j.until)).toEqual({ ok: false, error: "stopped" });
    expect(await balance(a.id)).toBe(0);
    expect(await extendRows(a.id)).toHaveLength(0);
    expect(await events(a.id)).toEqual([]);
  });

  it("a3: маршрут остановленной компании — 403 company_stopped (охранник), ни строки в журнале, срок прежний; компания снова в работе — то же подтверждение проходит и списывает ровно одну планировку", async () => {
    const a = await make("Остановлена и снята", { size: 5, stopped: true });
    const j = await job(a.id, 100);
    const r = await lkExtend(a.cookie, j.id, { expiresAt: j.until });
    expect(r.status).toBe(403);
    expect(await r.json()).toEqual({ error: "company_stopped" });
    expect(await balance(a.id)).toBe(5);
    expect(await extendRows(a.id)).toHaveLength(0);
    expect(await untilOf(j.id)).toBe(j.until);
    await pg`update partners set stopped = false where id = ${a.id}`;
    const ok = await lkExtend(a.cookie, j.id, { expiresAt: j.until });
    expect(ok.status).toBe(200);
    expect(((await ok.json()) as { remaining: number }).remaining).toBe(4);
    expect(await balance(a.id)).toBe(4);
    const rows = await extendRows(a.id);
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ qty: -1, job_id: j.id });
    expect(Number(rows[0]!.staff_id)).toBe(a.staff);
  });

  it("a3: остановка видна только по ЭТОЙ компании: соседняя рабочая компания продлевает, остановленная — нет; у остановленной чужой тур тоже «не найден», а не «stopped»", async () => {
    const stopped = await make("Стоит", { size: 5, stopped: true });
    const work = await make("Работает", { size: 5 });
    const jw = await job(work.id, 100);
    expect(await L.limit.extendTour(stopped.id, jw.id, jw.until)).toEqual({ ok: false, error: "not_found" });
    expect(await L.limit.extendTour(work.id, jw.id, jw.until)).toMatchObject({ ok: true, remaining: 4 });
    expect(await balance(stopped.id)).toBe(5);
    expect(await extendRows(stopped.id)).toHaveLength(0);
    expect(await balance(work.id)).toBe(4);
  });

  // ─── a9: сообщения «мало» и «исчерпан» ────────────────────────────────────────

  it("a9: остаток падает ниже «хватит на 14 суток» (темп 1 в сутки, было 14 → стало 13): одна строка limit.low с остатком, порогом 14, темпом и прежним пополнением; письмо — тема и текст; статус «ждёт» → «отправлено»", async () => {
    const a = await make("Мало 14", { size: 44, pace: 30 });      // 44 − 30 = 14; расход за 30 дней 30 → темп 1 в сутки
    expect(await balance(a.id)).toBe(14);
    const j = await job(a.id, 100);
    const r = await lkExtend(a.cookie, j.id, { expiresAt: j.until });
    expect(r.status).toBe(200);
    expect(((await r.json()) as { remaining: number }).remaining).toBe(13);
    const ev = await events(a.id);
    expect(ev).toHaveLength(1);
    expect(ev[0]!.type).toBe("limit.low");
    expect(ev[0]!.payload).toMatchObject({ remaining: 13, lastTopup: 44, thresholdDays: 14 });
    expect(Number(ev[0]!.payload.perDay)).toBe(1);
    expect(ev[0]!.mail_status, "письмо ещё не ушло").toBe("pending");
    const { sent, res } = await flush();
    expect(res.sent).toBe(1);
    expect(sent).toHaveLength(1);
    expect(sent[0]!.to).toBe(a.email);
    expect(sent[0]!.subject).toBe("remont-lab: остаток 13 — хватит менее чем на 14 дн.");
    expect(sent[0]!.text).toContain(`У «${a.name}» осталось планировок: 13.`);
    expect(sent[0]!.text).toContain("этого хватит менее чем на 14 дн.");
    expect(sent[0]!.text).toContain("(около 1 в сутки)");
    expect(sent[0]!.text).not.toContain("исчерпан");
    expect((await events(a.id))[0]!.mail_status).toBe("sent");
    // повтор письма не шлётся
    expect((await flush()).sent).toHaveLength(0);
  });

  it("a9: порог «менее 3 суток» (было 3 → стало 2): limit.low с порогом 3 и темой «…менее чем на 3 дн.»", async () => {
    const a = await make("Мало 3", { size: 33, pace: 30 });      // 33 − 30 = 3
    const j = await job(a.id, 100);
    expect((await lkExtend(a.cookie, j.id, { expiresAt: j.until })).status).toBe(200);
    const ev = await events(a.id);
    expect(ev.map((e) => e.type)).toEqual(["limit.low"]);
    expect(ev[0]!.payload).toMatchObject({ remaining: 2, lastTopup: 33, thresholdDays: 3 });
    const { sent } = await flush();
    expect(sent.map((s) => s.subject)).toEqual(["remont-lab: остаток 2 — хватит менее чем на 3 дн."]);
    expect(sent[0]!.text).toContain("осталось планировок: 2.");
  });

  it("a9: тот же порог второй раз не повторяется: продление следующего тура при остатке уже ниже порога новой строки не добавляет", async () => {
    const a = await make("Один раз", { size: 44, pace: 30 });
    const j1 = await job(a.id, 100);
    const j2 = await job(a.id, 100);
    expect((await lkExtend(a.cookie, j1.id, { expiresAt: j1.until })).status).toBe(200);     // 14 → 13: «мало 14»
    expect((await lkExtend(a.cookie, j2.id, { expiresAt: j2.until })).status).toBe(200);     // 13 → 12: порог уже пройден
    expect(await balance(a.id)).toBe(12);
    expect((await events(a.id)).map((e) => e.type)).toEqual(["limit.low"]);
    expect(await extendRows(a.id)).toHaveLength(2);
  });

  it("a9: последняя планировка (остаток 1 → 0): ровно одна строка limit.exhausted (остаток 0, прежнее пополнение), «мало» при этом НЕ пишется; письмо «пакет исчерпан» с текстом про отказ 402", async () => {
    const a = await make("Исчерпан", { size: 31, pace: 30 });      // остаток 1, темп 1 в сутки
    const j = await job(a.id, 100);
    const r = await lkExtend(a.cookie, j.id, { expiresAt: j.until });
    expect(r.status).toBe(200);
    expect(((await r.json()) as { remaining: number }).remaining).toBe(0);
    const ev = await events(a.id);
    expect(ev.map((e) => e.type)).toEqual(["limit.exhausted"]);
    expect(ev[0]!.payload).toMatchObject({ remaining: 0, lastTopup: 31 });
    expect(ev[0]!.payload.thresholdDays, "у «исчерпан» порога нет").toBeUndefined();
    expect(ev[0]!.mail_status).toBe("pending");
    const { sent, res } = await flush();
    expect(res.sent).toBe(1);
    expect(sent).toHaveLength(1);
    expect(sent[0]!.to).toBe(a.email);
    expect(sent[0]!.subject).toBe("remont-lab: пакет планировок исчерпан");
    expect(sent[0]!.text).toContain(`У «${a.name}» закончился пакет планировок: новые планировки не принимаются (ответ 402 «limit_exhausted»).`);
    expect(sent[0]!.text).toContain("Уже принятые доделаем.");
    expect((await events(a.id))[0]!.mail_status).toBe("sent");
  });

  it("a9: после «исчерпан» продление отказывает 402 limit_exhausted и не пишет ни журнал, ни сообщение; после нового пополнения «исчерпан» можно получить снова", async () => {
    const a = await make("Пополнение", { size: 1 });
    const j1 = await job(a.id, 100);
    const j2 = await job(a.id, 100);
    expect((await lkExtend(a.cookie, j1.id, { expiresAt: j1.until })).status).toBe(200);
    expect((await events(a.id)).map((e) => e.type)).toEqual(["limit.exhausted"]);
    for (let i = 0; i < 2; i++) {
      const r = await lkExtend(a.cookie, j2.id, { expiresAt: j2.until });
      expect(r.status).toBe(402);
      expect(await r.json()).toEqual({ error: "limit_exhausted" });
    }
    expect(await balance(a.id)).toBe(0);
    expect(await extendRows(a.id)).toHaveLength(1);
    expect(await untilOf(j2.id)).toBe(j2.until);
    expect((await events(a.id)).map((e) => e.type), "отказ сообщений не добавляет").toEqual(["limit.exhausted"]);
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${a.id}, 'paid', 1, 130)`;
    expect((await lkExtend(a.cookie, j2.id, { expiresAt: j2.until })).status).toBe(200);
    expect((await events(a.id)).map((e) => e.type)).toEqual(["limit.exhausted", "limit.exhausted"]);
  });

  it("a9: тихо, где сообщения быть не должно: нулевой темп (за 30 дней ничего не принято) — ни «мало», ни письма; большой остаток при малом темпе — тоже", async () => {
    const q1 = await make("Нет темпа", { size: 14 });                  // темп 0: хватит «бесконечно»
    const j1 = await job(q1.id, 100);
    expect((await lkExtend(q1.cookie, j1.id, { expiresAt: j1.until })).status).toBe(200);
    expect(await balance(q1.id)).toBe(13);
    expect(await events(q1.id)).toEqual([]);
    const q2 = await make("Большой остаток", { size: 1000, pace: 5 });
    const j2 = await job(q2.id, 100);
    expect((await lkExtend(q2.cookie, j2.id, { expiresAt: j2.until })).status).toBe(200);
    expect(await events(q2.id)).toEqual([]);
    expect((await flush()).sent).toHaveLength(0);
  });

  it("a9: уведомления выключены (low_mail = false): строка сообщения есть, письмо НЕ уходит, статус «off»", async () => {
    const a = await make("Выключено", { size: 31, pace: 30, lowMail: false });
    const j = await job(a.id, 100);
    expect((await lkExtend(a.cookie, j.id, { expiresAt: j.until })).status).toBe(200);
    expect((await events(a.id)).map((e) => e.type)).toEqual(["limit.exhausted"]);
    const { sent, res } = await flush();
    expect(sent).toEqual([]);
    expect(res.sent).toBe(0);
    expect((await events(a.id))[0]!.mail_status).toBe("off");
  });

  it("a9: повтор и ошибка сообщений не плодят: повтор того же подтверждения (409 changed) и отказ «остановлена» ничего не добавляют; сообщение одно на одно настоящее продление", async () => {
    const a = await make("Повтор", { size: 31, pace: 30 });
    const j = await job(a.id, 100);
    expect((await lkExtend(a.cookie, j.id, { expiresAt: j.until })).status).toBe(200);
    for (let i = 0; i < 3; i++) {
      const again = await lkExtend(a.cookie, j.id, { expiresAt: j.until });
      expect(again.status).toBe(409);
      expect(await again.json()).toEqual({ error: "changed" });
    }
    await pg`update partners set stopped = true where id = ${a.id}`;
    expect(await L.limit.extendTour(a.id, j.id, j.until)).toEqual({ ok: false, error: "changed" });   // срок уже другой: «changed» раньше «stopped»
    expect(await balance(a.id)).toBe(0);
    expect(await extendRows(a.id)).toHaveLength(1);
    expect((await events(a.id)).map((e) => e.type)).toEqual(["limit.exhausted"]);
  });
});
