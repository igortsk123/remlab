import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z4483 (доделка к Z4464, план Астры №69, О5; ДЕНЬГИ). Выжила поломка p06: в `limitEventSql` (lib/partner-api/limit.ts) убрана защита «одно сообщение на порог после последнего пополнения»
// (`where not exists (… partner_webhook_outbox …)`). Тест Z4464 «тот же порог второй раз не повторяется» её не закрывает: там остаток только падает (14 → 13 → 12), порог 14 сут. пересекается один раз, защите нечего защищать.
// Случай, где повторное сообщение ДЕЙСТВИТЕЛЬНО возможно, есть — остаток вырос без нового пополнения и упал снова:
//   • возврат резерва (`refund`, +1: задание не получилось или «не план») — остаток 13 снова 14 → следующее продление опять «переходит» порог;
//   • то же у «исчерпан»: возврат поднял остаток с 0 до 1, продление снова сводит его в 0.
// Без защиты письмо «мало»/«исчерпан» ушло бы партнёру второй раз за одно пополнение. Два одновременных продления (или повтор вызова с тем же Idempotency-Key) до него НЕ доходят: партнёр заблокирован на время транзакции,
// остаток идёт только вниз, повтор отдаёт прежний ответ и ничего не пишет — это тоже проверено ниже (отдельные проверки, чтобы название не обещало лишнего).
// Правило владельца TG 2000: продление, повтор, ошибка = 0 рублей за лишнее; повторного письма нет.
// На НАСТОЯЩЕЙ Postgres (схема db/init, своя пустая база), без подстановок. Только при TEST_DATABASE_URL. Только тест: код lib и app не меняется. Сам тест Z4464 (`lk-extend-tour-extra-db`) не менялся.

const URL = process.env.TEST_DATABASE_URL;
const OWN = "m".repeat(40);
const P = "lkle-";

type Lib = { limit: typeof import("@/lib/partner-api/limit"); mail: typeof import("@/lib/partner-api/limit-mail") };
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;

type Made = { id: string; email: string; name: string };
/** Партнёр с пакетом `size`; `pace` — сколько планировок принято за последние 30 дней (строки «резерв» — они задают темп); остаток = size − pace. Задания резервов: `<id>-r0`, `<id>-r1`… */
async function make(label: string, o: { size: number; pace?: number }): Promise<Made> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  const email = `${id}@lkle-test.example`;
  const name = `Тест ${label}`;
  await pg`insert into partners (id, name, mode, email, stopped, low_mail) values (${id}, ${name}, 'live', ${email}, false, true)`;
  if (o.size > 0) await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${id}, 'paid', ${o.size}, 130)`;
  for (let i = 0; i < (o.pace ?? 0); i++) await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${id}, 'reserve', -1, ${`${id}-r${i}`})`;
  return { id, email, name };
}
/** Возврат резерва: +1 к остатку без нового пополнения (так остаток и растёт по-настоящему: задание не получилось). */
const refund = (a: Made, i: number) => pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${a.id}, 'refund', 1, ${`${a.id}-r${i}`})`;
/** Резервы старше 30 дней: остаток уменьшают, а темп (расход за 30 дней) — нет. */
async function oldReserves(a: Made, k: number) {
  for (let i = 0; i < k; i++) await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id, created_at) values (${a.id}, 'reserve', -1, ${`${a.id}-old${i}`}, now() - interval '40 days')`;
}
async function job(partner: string, days = 100): Promise<{ id: string; until: string }> {
  const id = `${P}${Math.random().toString(36).slice(2, 12)}${String(++n).padStart(5, "0")}`.slice(0, 22).padEnd(22, "x");
  const [r] = await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, partner_ref, created_at, result_expires_at, expires_at)
    values (${id}, 'done', 'image/png', 10, ${partner}, ${`ref-${n}`}, now() - interval '65 days', now() + ${days + " days"}::interval, now() + ${days + " days"}::interval)
    returning to_char(result_expires_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as until`;
  return { id, until: r!.until as string };
}
const balance = async (id: string) => Number((await pg`select coalesce(sum(qty), 0)::int as n from partner_limit_ledger where partner_id = ${id}`)[0]!.n);
const extendRows = async (id: string) => pg`select qty::int as qty, job_id from partner_limit_ledger where partner_id = ${id} and kind = 'extend' order by id`;
type Ev = { type: string; payload: { remaining?: number; lastTopup?: number; thresholdDays?: number }; mail_status: string | null };
const events = async (id: string) => (await pg`select type, payload, mail_status from partner_webhook_outbox where partner_id = ${id} order by id`) as unknown as Ev[];
const brief = (ev: Ev[]) => ev.map((e) => (e.payload.thresholdDays === undefined ? e.type : `${e.type}/${e.payload.thresholdDays}`));
const ext = (a: Made, j: { id: string; until: string }) => L.limit.extendTour(a.id, j.id, j.until);
const flush = async (): Promise<string[]> => {
  const sent: string[] = [];
  await L.mail.flushPartnerMails(new Date(Date.now() + 1000), async (to, subject) => { if (to.startsWith(P)) sent.push(subject); return true; }, { PARTNER_API: "1" });
  return sent;
};

describe.skipIf(!URL)("Z4483 №69: одно сообщение «мало»/«исчерпан» на порог после пополнения — даже когда остаток вырос и упал снова (real postgres)", () => {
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
    L = { limit: await import("@/lib/partner-api/limit"), mail: await import("@/lib/partner-api/limit-mail") };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_webhook_outbox where partner_id like ${P + "%"}`;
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

  it("«мало, 14 суток»: остаток вырос возвратом резерва (13 → 14) и упал снова (→ 13) — новой строки нет, письмо одно, две планировки списаны честно (по одной)", async () => {
    const a = await make("Возврат мало", { size: 44, pace: 30 });      // остаток 14, темп 1 в сутки
    const j1 = await job(a.id), j2 = await job(a.id);
    expect(await ext(a, j1)).toMatchObject({ ok: true, remaining: 13 });
    expect(brief(await events(a.id))).toEqual(["limit.low/14"]);
    await refund(a, 0);
    expect(await balance(a.id), "возврат поднял остаток").toBe(14);
    expect(await ext(a, j2)).toMatchObject({ ok: true, remaining: 13 });
    const ev = await events(a.id);
    expect(brief(ev), "порог 14 сут. уже сообщён после этого пополнения").toEqual(["limit.low/14"]);
    expect(ev[0]!.payload).toMatchObject({ remaining: 13, lastTopup: 44, thresholdDays: 14 });
    expect(await extendRows(a.id)).toHaveLength(2);
    expect(await balance(a.id)).toBe(13);
    expect(await flush(), "партнёру ушло одно письмо").toEqual(["remont-lab: остаток 13 — хватит менее чем на 14 дн."]);
    expect(await flush()).toEqual([]);
  });

  it("«мало»: после НОВОГО пополнения тот же порог пишется снова (защита держит «после последнего пополнения», а не «навсегда»)", async () => {
    const a = await make("Пополнение мало", { size: 44, pace: 30 });
    const j1 = await job(a.id), j2 = await job(a.id), j3 = await job(a.id);
    expect(await ext(a, j1)).toMatchObject({ ok: true, remaining: 13 });
    await refund(a, 0);
    expect(await ext(a, j2)).toMatchObject({ ok: true, remaining: 13 });
    expect(brief(await events(a.id))).toEqual(["limit.low/14"]);
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${a.id}, 'paid', 1, 130)`;      // новое пополнение: остаток 14
    expect(await balance(a.id)).toBe(14);
    expect(await ext(a, j3)).toMatchObject({ ok: true, remaining: 13 });
    const ev = await events(a.id);
    expect(brief(ev)).toEqual(["limit.low/14", "limit.low/14"]);
    expect(ev[1]!.payload).toMatchObject({ remaining: 13, lastTopup: 1, thresholdDays: 14 });
  });

  it("«исчерпан»: возврат поднял остаток 0 → 1, продление снова сводит его в 0 — второго «пакет исчерпан» нет; после нового пополнения — есть", async () => {
    const a = await make("Возврат исчерпан", { size: 31, pace: 30 });      // остаток 1
    const j1 = await job(a.id), j2 = await job(a.id), j3 = await job(a.id);
    expect(await ext(a, j1)).toMatchObject({ ok: true, remaining: 0 });
    expect(brief(await events(a.id))).toEqual(["limit.exhausted"]);
    await refund(a, 0);
    expect(await balance(a.id)).toBe(1);
    expect(await ext(a, j2)).toMatchObject({ ok: true, remaining: 0 });
    expect(brief(await events(a.id)), "второй «исчерпан» за то же пополнение не пишется").toEqual(["limit.exhausted"]);
    expect(await extendRows(a.id)).toHaveLength(2);
    expect(await flush()).toEqual(["remont-lab: пакет планировок исчерпан"]);
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${a.id}, 'paid', 1, 130)`;
    expect(await ext(a, j3)).toMatchObject({ ok: true, remaining: 0 });
    expect(brief(await events(a.id))).toEqual(["limit.exhausted", "limit.exhausted"]);
  });

  it("пороги независимы: «14 суток» и «3 суток» — каждый по разу; повтор «3 суток» после возврата не пишется", async () => {
    const a = await make("Два порога", { size: 44, pace: 30 });      // остаток 14, темп 1 в сутки
    const j1 = await job(a.id), j2 = await job(a.id), j3 = await job(a.id);
    expect(await ext(a, j1)).toMatchObject({ ok: true, remaining: 13 });
    await oldReserves(a, 10);      // остаток 3, темп прежний (резервы старше 30 дней в темп не входят)
    expect(await balance(a.id)).toBe(3);
    expect(await ext(a, j2)).toMatchObject({ ok: true, remaining: 2 });
    expect(brief(await events(a.id)), "порог 3 сут. не глушится порогом 14").toEqual(["limit.low/14", "limit.low/3"]);
    await refund(a, 1);
    expect(await ext(a, j3)).toMatchObject({ ok: true, remaining: 2 });
    expect(brief(await events(a.id)), "и «3 суток» второй раз не пишется").toEqual(["limit.low/14", "limit.low/3"]);
  });

  it("защита — по партнёру: у соседнего партнёра тот же порог пишется свой, а не глушится чужой строкой", async () => {
    const a = await make("Сосед А", { size: 44, pace: 30 });
    const b = await make("Сосед Б", { size: 44, pace: 30 });
    const ja = await job(a.id), jb = await job(b.id);
    expect(await ext(a, ja)).toMatchObject({ ok: true, remaining: 13 });
    expect(await ext(b, jb)).toMatchObject({ ok: true, remaining: 13 });
    expect(brief(await events(a.id))).toEqual(["limit.low/14"]);
    expect(brief(await events(b.id))).toEqual(["limit.low/14"]);
    expect((await events(b.id))[0]!.payload).toMatchObject({ remaining: 13, lastTopup: 44, thresholdDays: 14 });
  });

  it("два одновременных продления разных туров: партнёр заблокирован на время транзакции — оба проходят по очереди (14 → 13 → 12), сообщение «мало» одно, с остатком 13", async () => {
    const a = await make("Гонка двух", { size: 44, pace: 30 });
    const j1 = await job(a.id), j2 = await job(a.id);
    const [r1, r2] = await Promise.all([ext(a, j1), ext(a, j2)]);
    expect([r1.ok, r2.ok]).toEqual([true, true]);
    expect(await balance(a.id)).toBe(12);
    expect(await extendRows(a.id)).toHaveLength(2);
    const ev = await events(a.id);
    expect(brief(ev)).toEqual(["limit.low/14"]);
    expect(ev[0]!.payload).toMatchObject({ remaining: 13 });
  });

  it("повтор вызова: один тур четыре раза одновременно — со сроком (один проходит, три «changed») и с одним Idempotency-Key (одно продление, три повтора); списана одна планировка, сообщение одно", async () => {
    const a = await make("Повтор вызова", { size: 44, pace: 30 });
    const j = await job(a.id);
    const byTerm = await Promise.all([1, 2, 3, 4].map(() => ext(a, j)));
    expect(byTerm.filter((r) => r.ok)).toHaveLength(1);
    expect(byTerm.filter((r) => !r.ok).map((r) => (r.ok ? "" : r.error))).toEqual(["changed", "changed", "changed"]);
    expect(await balance(a.id)).toBe(13);
    expect(brief(await events(a.id))).toEqual(["limit.low/14"]);
    const b = await make("Повтор ключа", { size: 44, pace: 30 });
    const jb = await job(b.id);
    const byKey = await Promise.all([1, 2, 3, 4].map(() => L.limit.extendTour(b.id, jb.id, undefined, "same-key-z4483")));
    expect(byKey.every((r) => r.ok)).toBe(true);
    expect(byKey.filter((r) => r.ok && r.replayed === true)).toHaveLength(3);
    expect(await balance(b.id)).toBe(13);
    expect(await extendRows(b.id)).toHaveLength(1);
    expect(brief(await events(b.id))).toEqual(["limit.low/14"]);
  });
});
