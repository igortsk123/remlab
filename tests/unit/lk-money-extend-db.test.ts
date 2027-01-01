import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z4056 (план Астры №69, О5 «Схема, лимит, деньги»): повтор ОДНОГО подтверждённого продления тура не расходует пакет дважды. Логика кабинета, не вид.
// Подтверждённое продление — это `POST /api/lk/plans/{id}/extend` со сроком, который человек видел на экране (`expiresAt`). Пока человек не подтвердил новый срок,
// повтор с тем же старым сроком (двойной клик, вторая вкладка, повтор запроса) — 409 `changed`: в журнале ничего не добавилось, срок не сдвинулся, остаток не ушёл в минус.
// На НАСТОЯЩЕЙ Postgres (схема db/init, своя пустая база), без подстановок. Только при TEST_DATABASE_URL. Соседние тесты (`lk-tour-extend-db`, `z130-extend-idem-db`) остаются как были:
// здесь — деньги по журналу строка за строкой, гонка, последняя планировка, повтор по Idempotency-Key на уровне функции.

const URL = process.env.TEST_DATABASE_URL;
const OWN = "m".repeat(40);
const P = "lkme-";

type Lib = {
  ext: typeof import("@/app/api/lk/plans/[id]/extend/route");
  lk: typeof import("@/lib/lk/session");
  limit: typeof import("@/lib/partner-api/limit");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;

// адреса по порядку, не случайные: случайные иногда совпадают и делят счётчик частоты входа
let ipSeq = 0;
const ip = () => `198.52.${1 + Math.floor(ipSeq / 250) % 250}.${1 + (ipSeq++ % 250)}`;
const ctx = (id: string) => ({ params: Promise.resolve({ id }) });
const lkExtend = (cookie: string, id: string, body: unknown) =>
  L.ext.POST(new Request(`https://x.test/api/lk/plans/${id}/extend`, {
    method: "POST", headers: { "content-type": "application/json", "x-forwarded-for": ip(), cookie }, body: JSON.stringify(body),
  }), ctx(id));

/** Партнёр с пакетом `size` планировок (0 — без пакета) и администратором; `stopped` — компания остановлена. */
async function make(name: string, size: number, stopped = false): Promise<{ id: string; cookie: string; staff: number }> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email, stopped) values (${id}, ${name}, 'live', ${`${id}@lkme-test.example`}, ${stopped})`;
  if (size > 0) await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${id}, 'paid', ${size}, 130)`;
  const [s] = await pg`insert into partner_staff (partner_id, email, role) values (${id}, ${`${id}@lkme-test.example`}, 'admin') returning id`;
  return { id, staff: Number(s!.id), cookie: `${L.lk.LK_COOKIE}=${L.lk.signLkToken(Number(s!.id), Date.now())!}` };
}

/** Готовое задание: срок тура — через `days` дней от сейчас. `until` — срок, который человек видит на экране. */
async function job(partner: string, days = 100): Promise<{ id: string; until: string }> {
  const id = `${P}${Math.random().toString(36).slice(2, 12)}${String(++n).padStart(5, "0")}`.slice(0, 22).padEnd(22, "x");
  const [r] = await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, partner_ref, created_at, result_expires_at, expires_at)
    values (${id}, 'done', 'image/png', 10, ${partner}, ${`ref-${n}`}, now() - interval '65 days', now() + ${days + " days"}::interval, now() + ${days + " days"}::interval)
    returning to_char(result_expires_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as until`;
  return { id, until: r!.until as string };
}
const dayDiff = (a: string, b: string) => Math.round((Date.parse(b) - Date.parse(a)) / 86400000);
const balance = async (id: string) => Number((await pg`select coalesce(sum(qty), 0)::int as n from partner_limit_ledger where partner_id = ${id}`)[0]!.n);
const extendRows = async (id: string) => pg`select qty::int as qty, job_id, staff_id, note from partner_limit_ledger where partner_id = ${id} and kind = 'extend' order by id`;
const untilOf = async (jobId: string) => (await pg`select to_char(result_expires_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as r from trial_jobs where id = ${jobId}`)[0]!.r as string;

describe.skipIf(!URL)("Z4056 №69: повтор одного подтверждённого продления не расходует пакет дважды (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = OWN;
    process.env.PARTNER_API = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 12, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      ext: await import("@/app/api/lk/plans/[id]/extend/route"),
      lk: await import("@/lib/lk/session"),
      limit: await import("@/lib/partner-api/limit"),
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

  it("подтверждённое продление: ровно одна строка «extend» на −1 на это задание с автором, срок +365 от текущего конца, остаток на 1 меньше", async () => {
    const a = await make("Одно", 5);
    const j = await job(a.id, 100);
    const r = await lkExtend(a.cookie, j.id, { expiresAt: j.until });
    expect(r.status).toBe(200);
    const b = (await r.json()) as { ok: boolean; expiresAt: string; remaining: number };
    expect(b.ok).toBe(true);
    expect(b.remaining).toBe(4);
    expect(dayDiff(j.until, b.expiresAt)).toBe(365);
    expect(await balance(a.id)).toBe(4);
    const rows = await extendRows(a.id);
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ qty: -1, job_id: j.id });
    expect(Number(rows[0]!.staff_id), "автор продления записан в журнал").toBe(a.staff);
    expect(String(rows[0]!.note)).toContain("365");
    expect(await untilOf(j.id)).toBe(b.expiresAt);
  });

  it("повтор того же подтверждения (двойной клик, повтор запроса): 409 changed, пакет не расходуется второй раз, срок не сдвигается, остаток не уходит вниз", async () => {
    const a = await make("Двойной клик", 5);
    const j = await job(a.id, 100);
    const first = await lkExtend(a.cookie, j.id, { expiresAt: j.until });
    expect(first.status).toBe(200);
    const after = await untilOf(j.id);
    for (let i = 0; i < 3; i++) {
      const again = await lkExtend(a.cookie, j.id, { expiresAt: j.until });
      expect(again.status, `повтор ${i + 1}`).toBe(409);
      expect(await again.json()).toEqual({ error: "changed" });
    }
    expect(await balance(a.id)).toBe(4);
    expect(await extendRows(a.id)).toHaveLength(1);
    expect(await untilOf(j.id)).toBe(after);
    expect(dayDiff(j.until, after)).toBe(365);
  });

  it("гонка: восемь одинаковых подтверждений разом — одно 200 и семь 409 changed; списана одна планировка, срок +365 один раз", async () => {
    const a = await make("Гонка", 10);
    const j = await job(a.id, 100);
    const rs = await Promise.all(Array.from({ length: 8 }, () => lkExtend(a.cookie, j.id, { expiresAt: j.until })));
    const codes = rs.map((r) => r.status).sort();
    expect(codes).toEqual([200, 409, 409, 409, 409, 409, 409, 409]);
    for (const r of rs) if (r.status === 409) expect(await r.json()).toEqual({ error: "changed" });
    expect(await balance(a.id)).toBe(9);
    expect(await extendRows(a.id)).toHaveLength(1);
    expect(dayDiff(j.until, await untilOf(j.id))).toBe(365);
  });

  it("последняя планировка: после продления остаток 0, повтор — 409 changed (не 402), остаток остаётся 0 — ниже нуля не уходит, второй строки нет", async () => {
    const a = await make("Последняя", 1);
    const j = await job(a.id, 100);
    const r1 = await lkExtend(a.cookie, j.id, { expiresAt: j.until });
    expect(r1.status).toBe(200);
    expect(((await r1.json()) as { remaining: number }).remaining).toBe(0);
    const r2 = await lkExtend(a.cookie, j.id, { expiresAt: j.until });
    expect(r2.status).toBe(409);
    expect(await r2.json()).toEqual({ error: "changed" });
    expect(await balance(a.id)).toBe(0);
    expect(await extendRows(a.id)).toHaveLength(1);
  });

  it("новое подтверждение — это новое продление: с тем сроком, который человек увидел после первого, списывается ещё одна планировка и срок +365 ещё раз", async () => {
    const a = await make("Новое", 5);
    const j = await job(a.id, 100);
    const r1 = await lkExtend(a.cookie, j.id, { expiresAt: j.until });
    const u1 = ((await r1.json()) as { expiresAt: string }).expiresAt;
    const r2 = await lkExtend(a.cookie, j.id, { expiresAt: u1 });
    expect(r2.status).toBe(200);
    expect(((await r2.json()) as { remaining: number }).remaining).toBe(3);
    expect(await balance(a.id)).toBe(3);
    expect(await extendRows(a.id)).toHaveLength(2);
    expect(dayDiff(j.until, await untilOf(j.id))).toBe(730);
    expect((await lkExtend(a.cookie, j.id, { expiresAt: u1 })).status).toBe(409);      // прежний срок снова устарел
    expect(await balance(a.id)).toBe(3);
  });

  it("повтор по одному туру не мешает другому: второй тур подтверждается со своим сроком и списывается отдельно, строки журнала — по одной на тур", async () => {
    const a = await make("Два тура", 5);
    const j1 = await job(a.id, 100);
    const j2 = await job(a.id, 200);
    expect((await lkExtend(a.cookie, j1.id, { expiresAt: j1.until })).status).toBe(200);
    expect((await lkExtend(a.cookie, j1.id, { expiresAt: j1.until })).status).toBe(409);
    expect((await lkExtend(a.cookie, j2.id, { expiresAt: j2.until })).status).toBe(200);
    expect((await lkExtend(a.cookie, j2.id, { expiresAt: j2.until })).status).toBe(409);
    expect(await balance(a.id)).toBe(3);
    const rows = await extendRows(a.id);
    expect(rows.map((r) => r.job_id).sort()).toEqual([j1.id, j2.id].sort());
    expect(dayDiff(j1.until, await untilOf(j1.id))).toBe(365);
    expect(dayDiff(j2.until, await untilOf(j2.id))).toBe(365);
  });

  it("нет планировок: 402 limit_exhausted и при повторе; журнал и срок не тронуты, остаток не ниже нуля", async () => {
    const a = await make("Пустой", 0);
    const j = await job(a.id, 100);
    for (let i = 0; i < 2; i++) {
      const r = await lkExtend(a.cookie, j.id, { expiresAt: j.until });
      expect(r.status).toBe(402);
      expect(await r.json()).toEqual({ error: "limit_exhausted" });
    }
    expect(await balance(a.id)).toBe(0);
    expect(await extendRows(a.id)).toHaveLength(0);
    expect(await untilOf(j.id)).toBe(j.until);
  });

  it("остановленная компания: продление не проходит и не списывает (ни с первого раза, ни при повторе)", async () => {
    const a = await make("Остановлена", 5, true);
    const j = await job(a.id, 100);
    for (let i = 0; i < 2; i++) expect((await lkExtend(a.cookie, j.id, { expiresAt: j.until })).status).toBe(403);
    expect(await balance(a.id)).toBe(5);
    expect(await extendRows(a.id)).toHaveLength(0);
    expect(await untilOf(j.id)).toBe(j.until);
  });

  it("прямой вызов extendTour на остановленной компании (без маршрута): отказ stopped и ничего не списано — с автором, со сроком, с ключом и при повторе (Z4397)", async () => {
    const a = await make("Остановлена прямо", 5, true);
    const j = await job(a.id, 100);
    const calls: [string, Parameters<typeof L.limit.extendTour>][] = [
      ["без всего", [a.id, j.id]],
      ["со сроком с экрана", [a.id, j.id, j.until]],
      ["с Idempotency-Key", [a.id, j.id, undefined, "k-z4397-stop"]],
      ["с автором", [a.id, j.id, undefined, undefined, a.staff]],
      ["со всем сразу, повтор", [a.id, j.id, j.until, "k-z4397-stop", a.staff]],
    ];
    for (const [what, args] of calls) expect(await L.limit.extendTour(...args), what).toEqual({ ok: false, error: "stopped" });
    expect(await balance(a.id)).toBe(5);
    expect(await extendRows(a.id)).toHaveLength(0);
    expect(await untilOf(j.id)).toBe(j.until);
  });

  it("гонка «остановили» и «продлевают»: остановка ещё не зафиксирована, продление ждёт замок компании и после фиксации получает stopped — не списывает (Z4397)", async () => {
    const a = await make("Останавливают", 5);
    const j = await job(a.id, 100);
    let release!: () => void;
    let held!: () => void;
    const gate = new Promise<void>((r) => (release = r));
    const inside = new Promise<void>((r) => (held = r));
    const stopping = pg.begin(async (tx) => {
      await tx`update partners set stopped = true where id = ${a.id}`;
      held();
      await gate;
    });
    await inside;
    let done = false;
    const extending = L.limit.extendTour(a.id, j.id, j.until).finally(() => { done = true; });
    await new Promise((r) => setTimeout(r, 600));
    expect(done, "пока остановка не зафиксирована, продление должно ждать замок компании, а не идти мимо").toBe(false);
    release();
    await stopping;
    expect(await extending).toEqual({ ok: false, error: "stopped" });
    expect(await balance(a.id)).toBe(5);
    expect(await extendRows(a.id)).toHaveLength(0);
    expect(await untilOf(j.id)).toBe(j.until);
  });

  it("повтор по Idempotency-Key на уровне функции: тот же ключ — тот же ответ, вторая планировка не списана; другой ключ — новое продление", async () => {
    const a = await make("Ключ", 5);
    const j = await job(a.id, 100);
    const r1 = await L.limit.extendTour(a.id, j.id, undefined, "k-2026-01-01.A");
    expect(r1.ok).toBe(true);
    const r2 = await L.limit.extendTour(a.id, j.id, undefined, "k-2026-01-01.A");
    expect(r2).toMatchObject({ ok: true, replayed: true });
    if (r1.ok && r2.ok) expect(r2.expiresAt).toBe(r1.expiresAt);
    expect(await balance(a.id)).toBe(4);
    expect(await extendRows(a.id)).toHaveLength(1);
    const r3 = await L.limit.extendTour(a.id, j.id, undefined, "k-2026-01-01.B");
    expect(r3.ok).toBe(true);
    if (r3.ok) expect(r3.replayed).toBeUndefined();
    expect(await balance(a.id)).toBe(3);
    expect(await extendRows(a.id)).toHaveLength(2);
  });
});
