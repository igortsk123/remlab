import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { png } from "./_trial-helpers";

// Z195-Э2 (план vyzyvalshchik-01, Астра § 4 п. 4–6 и § 7): общий учёт платных вызовов чтения на сервере — один счёт, потолок переходов атомарно,
// события «выбран API → запрос отправлен → ответ → расход подтверждён», уборка не трогает задание с живой арендой, «начатое» — по `started_at`.
// Без платных вызовов и без сети: ответы подменены (в базу пишут тесты), время — параметр `now`. Гоняется только при TEST_DATABASE_URL.
const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `read-calls-${process.pid}`);
const TOKEN = "w".repeat(40);

type Lib = {
  repo: typeof import("@/lib/trial/repo-worker");
  create: typeof import("@/lib/trial/repo-create");
  calls: typeof import("@/lib/trial/read-calls");
  token: typeof import("@/lib/token");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;

const row = async (id: string) => (await pg`select * from trial_jobs where id = ${id}`)[0]!;

async function seed(over: { partner?: string; speed?: string } = {}) {
  const id = L.token.randomToken();
  const partPath = path.join(DIR, `${id}.part`);
  await fs.writeFile(partPath, png(100));
  await L.create.commitUpload({ partPath, mime: "image/png", bytes: 100, inputHash: "h".repeat(64), listing: "x" }, id, DIR);
  if (over.partner) await pg`update trial_jobs set partner_id = ${over.partner}, partner_speed = ${over.speed ?? "online"} where id = ${id}`;
  return id;
}

/** Задание взято воркером: id, номер попытки и токен аренды — то, что воркер несёт в `openCall`. */
async function leased(over: { partner?: string; speed?: string } = {}, worker = "w1") {
  const id = await seed(over);
  const c = await L.repo.claim(worker);
  expect(c?.id).toBe(id);
  return { id, attempt: c!.attempt, leaseToken: c!.leaseToken, worker };
}

/** `key` — отпечаток входа запроса (хеш): один открытый платный вызов на задание и отпечаток; разные запросы одного задания (комнаты) идут параллельно. */
const openIn = (j: { id: string; attempt: number; leaseToken: string; worker: string }, id: string, key = "plan", over: Record<string, unknown> = {}) => ({
  id, jobId: j.id, workerId: j.worker, key, phase: "", path: "api" as const, reason: "нет учётки", transition: true, attempt: j.attempt, leaseToken: j.leaseToken, ...over,
});

describe.skipIf(!URL)("Z195-Э2: учёт вызовов чтения (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    process.env.TRIAL_WORKER_TOKEN = TOKEN;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 4, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) {
        await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
      }
    });
    L = {
      repo: await import("@/lib/trial/repo-worker"),
      create: await import("@/lib/trial/repo-create"),
      calls: await import("@/lib/trial/read-calls").catch(() => ({}) as never),   // нет модуля — тесты учёта красные, а уборка и очередь проверяются на своём коде
      token: await import("@/lib/token"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  beforeEach(async () => {
    await pg`delete from trial_jobs`;
    await pg`delete from trial_workers`;
    await pg`delete from rate_limits where key like 'trial%'`;
    await fs.rm(DIR, { recursive: true, force: true });
    await fs.mkdir(DIR, { recursive: true });
    process.env.TRIAL_KOMNATY_SHOW = "1";
  });

  afterEach(() => {
    delete process.env.TRY_LOGIN;
    delete process.env.PARTNER_API;
  });

  afterAll(async () => {
    await pg?.end();
    await dbLock?.release();
    await fs.rm(DIR, { recursive: true, force: true });
    delete process.env.DATABASE_URL;
  });

  // ── один счёт переходов ────────────────────────────────────────────────────────────────────────────────────────────────────────────────

  it("пять одновременных переходов на API по одному заданию (по разным запросам) → ровно два, остальные api_cap; счёт — один, на сервере", async () => {
    const j = await leased();
    const keys = ["tablica", "plan", "komnaty", "proverka", "dorabotka"];
    const out = await Promise.all(keys.map((p, i) => L.calls.openCall(openIn(j, `c${i}`, p))));
    expect(out.filter((o) => o.ok)).toHaveLength(2);
    expect(out.filter((o) => !o.ok).map((o) => (o as { code: string }).code)).toEqual(["api_cap", "api_cap", "api_cap"]);
    expect(await L.calls.transitionsOf(j.id)).toBe(2);
  });

  it("задание партнёра «за сутки» (queue) — один переход, не два (одна принудительная попытка на 23-м часу)", async () => {
    const j = await leased({ partner: "p1", speed: "queue" });
    const a = await L.calls.openCall(openIn(j, "q1", "tablica"));
    const b = await L.calls.openCall(openIn(j, "q2", "plan"));
    expect(a.ok).toBe(true);
    expect(b).toMatchObject({ ok: false, code: "api_cap" });
  });

  it("рубильник «api» (transition=false): явный выбор владельца потолком не ограничен, но одновременный вызов того же запроса — один", async () => {
    const j = await leased();
    for (const [i, p] of ["a", "b", "c", "d"].entries()) expect((await L.calls.openCall(openIn(j, `r${i}`, p, { transition: false }))).ok).toBe(true);
    expect(await L.calls.openCall(openIn(j, "r-dup", "a", { transition: false }))).toMatchObject({ ok: false, code: "api_open" });
    expect(await L.calls.transitionsOf(j.id)).toBe(0);
  });

  it("повтор того же id вызова (воркер не получил ответ на open) — тот же вызов, счёт не растёт", async () => {
    const j = await leased();
    const a = await L.calls.openCall(openIn(j, "same"));
    const b = await L.calls.openCall(openIn(j, "same"));
    expect(a).toMatchObject({ ok: true, again: false });
    expect(b).toMatchObject({ ok: true, again: true });
    expect(await L.calls.transitionsOf(j.id)).toBe(1);
    expect((await pg`select count(*)::int as n from read_calls where job_id = ${j.id}`)[0]!.n).toBe(1);
  });

  it("чужая аренда (не тот токен / не та попытка) → вызов не открывается: платить за задание, которое ведёт другой, нельзя", async () => {
    const j = await leased();
    expect(await L.calls.openCall(openIn(j, "x1", "plan", { leaseToken: "z".repeat(24) }))).toMatchObject({ ok: false, code: "lease_lost" });
    expect(await L.calls.openCall(openIn(j, "x2", "plan", { attempt: j.attempt + 1 }))).toMatchObject({ ok: false, code: "lease_lost" });
    expect(await L.calls.transitionsOf(j.id)).toBe(0);
  });

  // ── ответ потерян: нет бесконтрольного повторного расхода ────────────────────────────────────────────────────────────────────────────────

  it("запрос ушёл, ответа нет: второй платный вызов того же запроса не стартует, пока первый не закрыт; закрыт ошибкой сети — можно (и он тоже в счёте)", async () => {
    const j = await leased();
    await L.calls.openCall(openIn(j, "first"));
    await L.calls.callEvent("first", "request_sent");
    expect(await L.calls.openCall(openIn(j, "second"))).toMatchObject({ ok: false, code: "api_open" });
    await L.calls.closeCall("first", { ok: false, errorCode: "api_network", requestSent: true });
    expect((await L.calls.openCall(openIn(j, "second"))).ok).toBe(true);
    expect(await L.calls.transitionsOf(j.id)).toBe(2);
  });

  it("воркер пропал на середине (вызов так и не закрыт): через срок вызова он «потерян», но в счёте остаётся — третьего платного не будет", async () => {
    const j = await leased();
    const t0 = new Date();
    await L.calls.openCall(openIn(j, "gone"), t0);
    await L.calls.callEvent("gone", "request_sent", undefined, t0);
    const later = new Date(t0.getTime() + 20 * 60_000);                       // дольше срока одного вызова (570 с + запас)
    expect((await L.calls.openCall(openIn(j, "next"), later)).ok).toBe(true);
    expect((await pg`select state from read_calls where id = 'gone'`)[0]!.state).toBe("lost");
    expect(await L.calls.openCall(openIn(j, "third", "plan"), later)).toMatchObject({ ok: false, code: "api_cap" });
  });

  it("запрос НЕ был отправлен (не успеваем / нет ключа): вызов «пустой», в счёт переходов не входит и место не занимает", async () => {
    const j = await leased();
    await L.calls.openCall(openIn(j, "e1"));
    await L.calls.closeCall("e1", { ok: false, errorCode: "api_no_time", requestSent: false });
    await L.calls.openCall(openIn(j, "e2", "plan"));
    await L.calls.closeCall("e2", { ok: false, errorCode: "api_no_key", requestSent: false });
    expect(await L.calls.transitionsOf(j.id)).toBe(0);
    expect((await L.calls.openCall(openIn(j, "e3"))).ok).toBe(true);
    expect((await pg`select state from read_calls where id = 'e1'`)[0]!.state).toBe("void");
  });

  // ── события и итог ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

  it("события по порядку: выбран API → запрос отправлен → ответ → расход подтверждён; длительность и деньги — в итоге вызова", async () => {
    const j = await leased();
    const t0 = new Date(Date.now() - 60_000);
    await L.calls.openCall(openIn(j, "ev"), t0);
    await L.calls.callEvent("ev", "request_sent", undefined, new Date(t0.getTime() + 1_000));
    await L.calls.callEvent("ev", "answer_received", { stop: "end_turn" }, new Date(t0.getTime() + 41_000));
    const r = await L.calls.closeCall("ev", { ok: true, usd: 0.4213, tokensIn: 52_000, tokensOut: 6_100 }, new Date(t0.getTime() + 42_000));
    expect(r.state).toBe("settled");
    const kinds = (await pg`select kind from read_call_events where call_id = 'ev' order by at, id`).map((e) => e.kind);
    expect(kinds).toEqual(["api_chosen", "request_sent", "answer_received", "spend_confirmed"]);
    const c = (await pg`select * from read_calls where id = 'ev'`)[0]!;
    expect(c).toMatchObject({ state: "settled", path: "api", transition: true, error_code: null, tokens_in: 52_000, tokens_out: 6_100, duration_ms: 42_000 });
    expect(Number(c.usd)).toBeCloseTo(0.4213, 4);
  });

  it("повторное закрытие того же вызова — тот же итог, расход не удваивается (ответ закрытия потерялся)", async () => {
    const j = await leased();
    await L.calls.openCall(openIn(j, "dbl"));
    await L.calls.closeCall("dbl", { ok: true, usd: 0.3 });
    const again = await L.calls.closeCall("dbl", { ok: true, usd: 0.3 });
    expect(again.state).toBe("settled");
    expect((await pg`select count(*)::int as n from read_call_events where call_id = 'dbl' and kind = 'spend_confirmed'`)[0]!.n).toBe(1);
  });

  it("аренда потеряна во время API: итог вызова всё равно записан (деньги ушли), помечен lease_lost; результат старого воркера сервер не принимает", async () => {
    const j = await leased();
    await L.calls.openCall(openIn(j, "ll"));
    await L.calls.callEvent("ll", "request_sent");
    await pg`update trial_jobs set lease_until = now() - interval '1 second' where id = ${j.id}`;
    const c2 = await L.repo.claim("w2");                                       // другой воркер перехватил задание
    expect(c2?.id).toBe(j.id);
    const r = await L.calls.closeCall("ll", { ok: true, usd: 0.5 });
    expect(r.state).toBe("settled");
    expect((await pg`select lease_lost from read_calls where id = 'll'`)[0]!.lease_lost).toBe(true);
    const kinds = (await pg`select kind from read_call_events where call_id = 'll'`).map((e) => e.kind);
    expect(kinds).toContain("lease_lost");
    expect(await L.repo.acceptResult({ id: j.id, attempt: j.attempt, leaseToken: j.leaseToken }, "{}", "h".repeat(64))).toBe("lease_lost");
  });

  // ── уборка и «начатое» ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────

  it("уборка не закрывает задание с живой арендой, даже если ему больше суток (дыра 4 Астры: оплаченное чтение не терять)", async () => {
    const j = await leased();
    await pg`update trial_jobs set created_at = now() - interval '26 hours' where id = ${j.id}`;
    const { db } = await import("@/lib/db");
    const { trialRetention } = await import("@/lib/trial/retention");
    await db().transaction((tx) => trialRetention(tx, new Date()));
    expect(await row(j.id)).toMatchObject({ status: "running", error_code: null });
  });

  it("аренда истекла, но API-вызов открыт (запрос в полёте) — уборка ждёт; вызова нет — закрывает, как и раньше", async () => {
    const withCall = await leased();
    await L.calls.openCall(openIn(withCall, "open-1"));
    await L.calls.callEvent("open-1", "request_sent");
    const without = await seed();
    await pg`update trial_jobs set status = 'running', attempt = 1, lease_until = now() - interval '5 minutes', created_at = now() - interval '26 hours' where id = ${without}`;
    await pg`update trial_jobs set lease_until = now() - interval '1 minute', created_at = now() - interval '26 hours' where id = ${withCall.id}`;
    const { db } = await import("@/lib/db");
    const { trialRetention } = await import("@/lib/trial/retention");
    await db().transaction((tx) => trialRetention(tx, new Date()));
    expect(await row(withCall.id)).toMatchObject({ status: "running" });
    expect(await row(without)).toMatchObject({ status: "failed", error_code: "stale" });
  });

  it("queue после таблицы комнат (attempt снова 0, started_at есть): начатое идёт раньше свежего online (дыра 3 Астры)", async () => {
    process.env.TRY_LOGIN = "1";
    const started = await seed({ partner: "p1", speed: "queue" });
    const fresh = await seed({ partner: "p1", speed: "online" });
    await pg`update trial_jobs set created_at = now() - interval '2 hours', started_at = now() - interval '1 hour', attempt = 0 where id = ${started}`;
    await pg`update trial_jobs set created_at = now() - interval '1 hour' where id = ${fresh}`;
    const first = await L.repo.claim("papi-1", "partner");
    expect(first?.id).toBe(started);
  });

  it("не начатое queue по-прежнему уступает online (правило очереди не сломано)", async () => {
    process.env.TRY_LOGIN = "1";
    const queue = await seed({ partner: "p1", speed: "queue" });
    const online = await seed({ partner: "p1", speed: "online" });
    await pg`update trial_jobs set created_at = now() - interval '2 hours' where id = ${queue}`;
    await pg`update trial_jobs set created_at = now() - interval '1 hour' where id = ${online}`;
    expect((await L.repo.claim("papi-1", "partner"))?.id).toBe(online);
  });
});
