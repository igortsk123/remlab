import { randomBytes } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import { sql } from "drizzle-orm";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { validPng as png } from "./_trial-helpers";

// Восстановление после сбоя между «задание готово» и «расчёт записан» (план Астры №1024, Z4196; правило владельца TG 2000: платим за законченную планировку, один резерв → один итог).
// Сбой изображаем триггером базы: статус задания (done / failed) записан, а строка итога в журнале пакета (charge / refund) — нет. Потом сбой снимается и идёт повторная обработка
// (`settleAll` — её зовёт таймер сигналов раз в минуту; `POST /api/internal/signals/flush`). Проверяем: итог записан РОВНО один раз на задание, остаток пакета верный, сообщение партнёру — одно,
// повторные и одновременные проходы ничего не добавляют. Задания сдаются с отметкой «мебель есть» (furniture: true): в main действует Z152-n1 — списание только с этой отметкой, без неё возврат; по правилу TG 2000 списание не зависит от мебели, и с отметкой оно то же, поэтому тест зелёный и до, и после перехода расчёта на TG 2000 (задачи 956/959/957/1021). Случаи «без отметки» и «без мебели» здесь НЕ проверяются: их итог меняется с переходом на TG 2000, это делает та задача.
// Гоняется только при TEST_DATABASE_URL (своя ПУСТАЯ база; CI — job с сервисом postgres), иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `lk-billing-recovery-db-${process.pid}`);
const SERVER_KEY = randomBytes(32).toString("base64");

type Lib = {
  keys: typeof import("@/lib/partner-api/keys");
  limit: typeof import("@/lib/partner-api/limit");
  repo: typeof import("@/lib/trial/repo-worker");
  settle: typeof import("@/lib/partner-api/settle");
  dbm: typeof import("@/lib/db");
  plans: typeof import("@/app/api/partner/v1/plans/route");
  flush: typeof import("@/app/api/internal/signals/flush/route");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let ip = 0;

async function partner(id: string, units: number): Promise<string> {
  await pg`insert into partners (id, name) values (${id}, ${id})`;
  const k = L.keys.newApiKey("test");
  await pg`insert into partner_keys (key_hash, partner_id, scopes) values (${k.hash}, ${id}, ${["api"]})`;
  if (units > 0) await L.limit.topup(id, "test", units);
  return k.key;
}
/** Загрузка планировки через ручку партнёра; отвечает кодом и номером задания. */
async function upload(key: string, ref: string, size = 2048): Promise<{ status: number; id?: string }> {
  const fd = new FormData();
  fd.append("externalRef", ref);
  fd.append("file", new Blob([new Uint8Array(png(size))]), "plan.png");
  const r = await L.plans.POST(new Request("http://app/api/partner/v1/plans", { method: "POST", body: fd,
    headers: { authorization: `Bearer ${key}`, "x-forwarded-for": `10.4.${Math.floor(++ip / 200)}.${ip % 200}` } }));
  const j = (await r.json()) as { id?: string };
  return { status: r.status, id: j.id };
}
async function post(key: string, ref: string, size = 2048): Promise<string> {
  const r = await upload(key, ref, size);
  expect(r.status).toBe(201);
  return r.id!;
}
async function take(id: string) {
  for (;;) {
    const c = await L.repo.claim("recov", "partner");
    if (!c) throw new Error("нет задания");
    if (c.id === id) return c;
    await L.repo.failJob({ id: c.id, attempt: c.attempt, leaseToken: c.leaseToken, code: "waiting_capacity", retryable: true, retryAfterSec: 600 });
  }
}
/** Воркер сдал результат (готово) с отметкой «мебель есть»: списание и по действующему расчёту (Z152-n1), и по правилу TG 2000 (планировка закончена). */
const done = async (id: string) => {
  const c = await take(id);
  expect(await L.repo.acceptResult({ id: c.id, attempt: c.attempt, leaseToken: c.leaseToken, furniture: true }, JSON.stringify({ version: 1 }), "e".repeat(64))).toBe("ok");
};
/** Воркер ответил «это не планировка» (ошибка без повтора). */
const notPlan = async (id: string) => {
  const c = await take(id);
  expect(await L.repo.failJob({ id: c.id, attempt: c.attempt, leaseToken: c.leaseToken, code: "not_plan", retryable: false })).toBe("failed");
};

const kinds = async (id: string) => (await pg`select kind from partner_limit_ledger where job_id = ${id} order by id`).map((r) => r.kind as string);
const itog = async () => Number((await pg`select count(*)::int as n from partner_limit_ledger where kind in ('charge', 'refund')`)[0]!.n);
const messages = async (id?: string) => (await pg`select type, job_id from partner_webhook_outbox where job_id is not null ${id ? pg`and job_id = ${id}` : pg``} order by id`).map((r) => r.type as string);
const vid = async (id: string) => (await L.limit.limitView(id))!;
const status = async (id: string) => (await pg`select status from trial_jobs where id = ${id}`)[0]!.status as string;

/** Сбой расчёта: пока триггер стоит, итог (charge / refund) в журнал не пишется — статус задания при этом записывается. */
const slomat = () => pg.unsafe(`create or replace function recov_boom() returns trigger language plpgsql as $$
  begin if new.kind in ('charge', 'refund') then raise exception 'recov boom'; end if; return new; end $$`)
  .then(() => pg.unsafe("create trigger recov_boom before insert on partner_limit_ledger for each row execute function recov_boom()"));
const pochinit = () => pg.unsafe("drop trigger if exists recov_boom on partner_limit_ledger");

describe.skipIf(!URL)("пакет партнёра: восстановление после сбоя расчёта (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    process.env.PARTNER_API = "1";
    process.env.PARTNER_SECRET_KEY = SERVER_KEY;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 6, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) {
        await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
      }
    });
    L = {
      keys: await import("@/lib/partner-api/keys"),
      limit: await import("@/lib/partner-api/limit"),
      repo: await import("@/lib/trial/repo-worker"),
      settle: await import("@/lib/partner-api/settle"),
      dbm: await import("@/lib/db"),
      plans: await import("@/app/api/partner/v1/plans/route"),
      flush: await import("@/app/api/internal/signals/flush/route"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  beforeEach(async () => {
    await pochinit();
    await pg`delete from partner_webhook_outbox`;
    await pg`delete from partner_limit_ledger`;
    await pg`delete from trial_jobs`;
    await pg`delete from partner_keys where 'api' = any(scopes)`;
    await pg`delete from partners`;
    await pg`delete from rate_limits where key like 'partner-api%'`;
    await fs.rm(DIR, { recursive: true, force: true });
    await fs.mkdir(DIR, { recursive: true });
    process.env.PARTNER_API = "1";
  });

  afterAll(async () => {
    await pochinit();
    await pg.unsafe("drop function if exists recov_boom()");
    await pg?.end();
    await dbLock?.release();
    await fs.rm(DIR, { recursive: true, force: true });
    delete process.env.DATABASE_URL;
    delete process.env.PARTNER_API;
    delete process.env.PARTNER_SECRET_KEY;
  });

  it("сбой между готовностью и расчётом: повторная обработка пишет итог один раз на задание — готово списывается, не-планировка возвращается, задания в очереди и в работе не считаются; ещё проходы ничего не меняют", async () => {
    const key = await partner("p-r1", 10);
    const a = await post(key, "r1-done");
    const b = await post(key, "r1-notplan");
    const w = await post(key, "r1-running");   // будет взято воркером и не закончено к моменту повторной обработки
    const q = await post(key, "r1-queued");    // останется в очереди
    await slomat();
    await done(a);
    await notPlan(b);
    const cw = await take(w);
    expect([await status(a), await status(b), await status(w), await status(q)]).toEqual(["done", "failed", "running", "queued"]);   // статусы записаны
    expect([await kinds(a), await kinds(b)]).toEqual([["reserve"], ["reserve"]]); // итога нет
    expect(await itog()).toBe(0);
    expect(await messages()).toEqual([]);
    expect(await L.settle.settleIfOn(L.dbm.db(), sql`${a}`), "сбой расчёта при смене статуса сообщается (false), а не прячется").toBe(false);
    expect(await kinds(a)).toEqual(["reserve"]);                                  // и половины итога после него нет
    expect(await vid("p-r1")).toMatchObject({ remaining: 6, reserved: 4 });      // все четыре резерва висят
    await pochinit();

    expect(await L.limit.settleAll()).toBe(2);                                   // повторная обработка — только закончившиеся (готово и не-планировка)
    expect([await kinds(a), await kinds(b)]).toEqual([["reserve", "charge"], ["reserve", "refund"]]);
    expect([await kinds(w), await kinds(q)], "задание в работе и в очереди рассчитывать рано: у них только резерв").toEqual([["reserve"], ["reserve"]]);
    expect([await status(w), await status(q)]).toEqual(["running", "queued"]);
    expect(await vid("p-r1")).toMatchObject({ remaining: 7, reserved: 2 });      // 10 − 1 списана; не-планировка вернулась; два задания ещё держат резерв
    expect(await messages(a)).toEqual(["plan.ready"]);
    expect(await messages(b)).toEqual(["plan.failed"]);
    expect([await messages(w), await messages(q)]).toEqual([[], []]);

    for (let i = 0; i < 3; i++) expect(await L.limit.settleAll()).toBe(0);       // сколько ни повторяй — то же, незаконченные по-прежнему не считаются
    expect(await itog()).toBe(2);
    expect([await kinds(w), await kinds(q)]).toEqual([["reserve"], ["reserve"]]);

    // потом они заканчиваются — каждое списывается ровно один раз
    expect(await L.repo.acceptResult({ id: cw.id, attempt: cw.attempt, leaseToken: cw.leaseToken, furniture: true }, JSON.stringify({ version: 1 }), "e".repeat(64))).toBe("ok");
    await done(q);
    expect(await L.limit.settleAll()).toBe(0);                                   // итог уже записан при готовности (сбоя нет) — повторная обработка ничего не добавляет
    expect([await kinds(w), await kinds(q)]).toEqual([["reserve", "charge"], ["reserve", "charge"]]);
    expect(await itog()).toBe(4);
    expect(await vid("p-r1")).toMatchObject({ remaining: 7, reserved: 0 });      // 10 − 3 списаны, возврат одной не-планировки
    expect((await messages()).sort()).toEqual(["plan.failed", "plan.ready", "plan.ready", "plan.ready"]);
  });

  it("одновременные проходы восстановления (два таймера, ручной запуск): итог и сообщение по каждому заданию — ровно одно, ни один проход не падает", async () => {
    const key = await partner("p-r2", 10);
    const ids: string[] = [];
    for (let i = 0; i < 4; i++) ids.push(await post(key, `r2-${i}`, 2048 + i * 100));
    await slomat();
    for (const id of ids) await done(id);
    await pochinit();

    const r = await Promise.allSettled([L.limit.settleAll(), L.limit.settleAll(), L.limit.settleAll(), L.limit.settleAll()]);
    expect(r.filter((x) => x.status === "rejected").map((x) => String((x as PromiseRejectedResult).reason))).toEqual([]);
    expect(r.reduce((s, x) => s + (x.status === "fulfilled" ? x.value : 0), 0)).toBe(4);   // каждое задание рассчитал ровно один проход
    for (const id of ids) expect(await kinds(id)).toEqual(["reserve", "charge"]);
    expect(await itog()).toBe(4);
    expect(await messages()).toEqual(["plan.ready", "plan.ready", "plan.ready", "plan.ready"]);
    expect(await vid("p-r2")).toMatchObject({ remaining: 6, reserved: 0 });
  });

  it("таймер сигналов (flush): сбой виден как ошибка, итог не пишется наполовину; после починки — один раз; дальше partnerSettled = 0", async () => {
    const prev = process.env.INTERNAL_API_TOKEN;
    process.env.INTERNAL_API_TOKEN = "t-recov";
    const call = async () => (await (await L.flush.POST(new Request("http://app/x", { method: "POST", headers: { "x-internal-token": "t-recov" } }))).json()) as Record<string, unknown>;
    try {
      const key = await partner("p-r3", 5);
      const a = await post(key, "r3-done");
      await done(a);
      await pg`delete from partner_limit_ledger where job_id = ${a} and kind in ('charge', 'refund')`;     // расчёт после готовности «не дошёл»
      await pg`delete from partner_webhook_outbox where job_id = ${a}`;                                           // и сообщение партнёру вместе с ним
      await slomat();
      expect(await call()).toHaveProperty("partnerSettled.error");
      expect(await kinds(a)).toEqual(["reserve"]);
      expect(await messages(a)).toEqual([]);
      await pochinit();
      expect((await call()).partnerSettled).toBe(1);
      expect((await call()).partnerSettled).toBe(0);
      expect(await kinds(a)).toEqual(["reserve", "charge"]);
      expect(await messages(a)).toEqual(["plan.ready"]);
      expect(await vid("p-r3")).toMatchObject({ remaining: 4, reserved: 0 });
    } finally {
      if (prev === undefined) delete process.env.INTERNAL_API_TOKEN; else process.env.INTERNAL_API_TOKEN = prev;
    }
  });

  it("ошибка, отмена и истечение до готовности планировки: после восстановления — один возврат на задание, остаток пакета вернулся; причина в сообщении", async () => {
    const key = await partner("p-r4", 10);
    const f = await post(key, "r4-failed");
    const x = await post(key, "r4-expired", 2100);
    const c = await post(key, "r4-cancelled", 2200);
    // статус записан, а расчёт не дошёл (сбой ровно между ними)
    await pg`update trial_jobs set status = 'failed', error_code = 'error' where id = ${f}`;
    await pg`update trial_jobs set status = 'expired' where id = ${x}`;
    await pg`update trial_jobs set status = 'cancelled' where id = ${c}`;
    expect(await vid("p-r4")).toMatchObject({ remaining: 7, reserved: 3 });
    expect(await L.limit.settleAll()).toBe(3);
    for (const id of [f, x, c]) expect(await kinds(id)).toEqual(["reserve", "refund"]);
    expect(await vid("p-r4")).toMatchObject({ remaining: 10, reserved: 0 });
    const why = (await pg`select job_id, payload->>'reason' as reason from partner_webhook_outbox where job_id is not null`).map((r) => [r.job_id, r.reason]);
    expect(Object.fromEntries(why)).toEqual({ [f]: "error", [x]: "expired", [c]: "cancelled" });
    expect(await L.limit.settleAll()).toBe(0);
    expect(await itog()).toBe(3);
  });

  it("повтор результата воркера после восстановления (воркер не знал, что итог записан): второго списания и второго сообщения нет", async () => {
    const key = await partner("p-r5", 3);
    const a = await post(key, "r5-done");
    const c = await take(a);
    const lease = { id: c.id, attempt: c.attempt, leaseToken: c.leaseToken, furniture: true };
    await slomat();
    expect(await L.repo.acceptResult(lease, JSON.stringify({ version: 1 }), "e".repeat(64))).toBe("ok");
    await pochinit();
    expect(await L.limit.settleAll()).toBe(1);
    await L.repo.acceptResult(lease, JSON.stringify({ version: 1 }), "e".repeat(64)).catch(() => "err");   // тот же результат пришёл ещё раз
    expect(await L.limit.settleAll()).toBe(0);
    expect(await L.settle.settleIfOn(L.dbm.db(), sql`${a}`), "повторный расчёт того же задания (как при повторе смены статуса) — не сбой").toBe(true);
    expect(await kinds(a)).toEqual(["reserve", "charge"]);
    expect(await messages(a)).toEqual(["plan.ready"]);
    expect(await vid("p-r5")).toMatchObject({ remaining: 2, reserved: 0 });
  });

  it("последняя единица: пока итог не записан, резерв держит её (новая загрузка — отказ); после восстановления единица свободна и тратится один раз", async () => {
    const key = await partner("p-r6", 1);
    const a = await post(key, "r6-a");
    await slomat();
    await notPlan(a);                                                             // не планировка: единица должна вернуться, но расчёт не дошёл
    expect((await upload(key, "r6-b", 2300)).status).toBe(402);                   // пока висит резерв — лимит исчерпан
    await pochinit();
    expect(await L.limit.settleAll()).toBe(1);
    expect(await vid("p-r6")).toMatchObject({ remaining: 1, reserved: 0 });
    const b = await post(key, "r6-b", 2300);                                      // единица вернулась — загрузка принята
    await done(b);
    expect(await L.limit.settleAll()).toBe(0);                                    // итог записан при смене статуса — догонять нечего
    expect(await kinds(b)).toEqual(["reserve", "charge"]);
    expect(await vid("p-r6")).toMatchObject({ remaining: 0, reserved: 0 });       // единица потрачена один раз
    expect(await itog()).toBe(2);
  });

  it("задания людей (без партнёра) восстановление не трогает: строк в журнале и сообщений нет", async () => {
    await pg`insert into trial_jobs (id, input_path, input_mime, input_bytes, status) values ('r7-human', 'r7humanjob000000000000.png', 'image/png', 1, 'done')`;
    expect(await L.limit.settleAll()).toBe(0);
    expect(await itog()).toBe(0);
    expect(await messages()).toEqual([]);
  });
});
