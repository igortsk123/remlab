import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { png } from "./_trial-helpers";

// Z195-Э4 (план vyzyvalshchik-01 п. 6, 8, 9; задание c2 15:50): на настоящем Postgres —
//   1) рубильник платного чтения на сервере: выключен → openCall(api) отвечает `api_off`, подписка и уже открытый вызов не затронуты, включили — снова можно; воркер дома и запасной слушаются одинаково;
//   2) тревоги по read_calls: дом молчит, лист ждёт без чтения, доля «нет денег»/«лимит шлюза», потерянные вызовы; не чаще срока на вид; отправка не вышла — повторим;
//   3) расходы за сутки: вызовы, деньги, по источнику; внутренние ручки — только с токеном.
// Гоняется только при TEST_DATABASE_URL.
const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `read-ops-${process.pid}`);
const TOKEN = "w".repeat(40);
const INTERNAL = "i".repeat(32);

type Lib = {
  repo: typeof import("@/lib/trial/repo-worker");
  create: typeof import("@/lib/trial/repo-create");
  calls: typeof import("@/lib/trial/read-calls");
  sw: typeof import("@/lib/trial/read-switch");
  alarms: typeof import("@/lib/trial/read-alarms");
  spend: typeof import("@/lib/trial/read-spend");
  callRoute: typeof import("@/app/api/trial/worker/call/route");
  spendRoute: typeof import("@/app/api/internal/read-spend/route");
  switchRoute: typeof import("@/app/api/internal/read-switch/route");
  token: typeof import("@/lib/token");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;

/** Задание в очереди возрастом `ageSec`. */
async function waiting(ageSec: number, speed: "queue" | null = null): Promise<string> {
  const id = L.token.randomToken();
  const partPath = path.join(DIR, `${id}.part`);
  await fs.writeFile(partPath, png(100));
  await L.create.commitUpload({ partPath, mime: "image/png", bytes: 100, inputHash: String(++n).padStart(64, "h"), listing: "x" }, id, DIR);
  await pg`update trial_jobs set created_at = now() - make_interval(secs => ${ageSec}), next_run_at = now() - interval '1 second' where id = ${id}`;
  if (speed) await pg`update trial_jobs set partner_speed = ${speed} where id = ${id}`;
  return id;
}
async function leased() {
  const id = await waiting(10);
  const c = await L.repo.claim("w1");
  return { id, attempt: c!.attempt, leaseToken: c!.leaseToken };
}
const open = (j: { id: string; attempt: number; leaseToken: string }, cid: string, over: Record<string, unknown> = {}) =>
  ({ id: cid, jobId: j.id, workerId: "w1", key: "k" + cid, phase: "", path: "api" as const, reason: "", transition: false, attempt: j.attempt, leaseToken: j.leaseToken, ...over });
/** Вызов в базе напрямую: `ago` минут назад. */
async function call(jobId: string, id: string, state: string, o: { ago?: number; path?: string; code?: string | null; usd?: number | null } = {}) {
  await pg`insert into read_calls (id, job_id, path, state, error_code, usd, opened_at, closed_at)
    values (${id}, ${jobId}, ${o.path ?? "api"}, ${state}, ${o.code ?? null}, ${o.usd ?? null}, now() - make_interval(mins => ${o.ago ?? 1}), ${["settled", "failed", "void"].includes(state) ? pg`now()` : null})`;
}
const seen = (id: string, sec: number) => pg`insert into trial_workers (id, last_seen) values (${id}, now() - make_interval(secs => ${sec})) on conflict (id) do update set last_seen = excluded.last_seen`;
const codes = async () => (await L.alarms.readAlarms()).map((a) => a.code).sort();

describe.skipIf(!URL)("Z195-Э4: рубильник, тревоги, расходы (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    process.env.TRIAL_WORKER_TOKEN = TOKEN;
    process.env.INTERNAL_API_TOKEN = INTERNAL;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      repo: await import("@/lib/trial/repo-worker"), create: await import("@/lib/trial/repo-create"), calls: await import("@/lib/trial/read-calls"),
      sw: await import("@/lib/trial/read-switch"), alarms: await import("@/lib/trial/read-alarms"), spend: await import("@/lib/trial/read-spend"),
      callRoute: await import("@/app/api/trial/worker/call/route"), spendRoute: await import("@/app/api/internal/read-spend/route"),
      switchRoute: await import("@/app/api/internal/read-switch/route"), token: await import("@/lib/token"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  beforeEach(async () => {
    await pg`delete from trial_jobs`;
    await pg`delete from trial_workers`;
    await pg`delete from read_alarm_sent`;
    await pg`update read_switch set paid_off = false, reason = '', changed_by = ''`;
    await pg`delete from rate_limits where key like 'trial%'`;
    await fs.rm(DIR, { recursive: true, force: true });
    await fs.mkdir(DIR, { recursive: true });
  });

  afterAll(async () => {
    await pg?.end();
    await dbLock?.release();
    await fs.rm(DIR, { recursive: true, force: true });
    delete process.env.DATABASE_URL;
    delete process.env.TRIAL_WORKER_TOKEN;
    delete process.env.INTERNAL_API_TOKEN;
  });

  // ── 1. рубильник ──────────────────────────────────────────────────────────────────────────────────────────────
  it("рубильник выключен: платный вызов не открывается (api_off), подписка и повтор уже открытого — проходят; включили — снова можно", async () => {
    const j = await leased();
    expect(await L.sw.getPaidRead()).toMatchObject({ off: false });
    expect(await L.calls.openCall(open(j, "ok-1"))).toEqual({ ok: true, again: false });
    await L.sw.setPaidRead(true, "нет денег на шлюзе", "директор");
    expect(await L.sw.getPaidRead()).toMatchObject({ off: true, reason: "нет денег на шлюзе", by: "директор" });
    expect(await L.calls.openCall(open(j, "off-1", { key: "kx" }))).toEqual({ ok: false, code: "api_off" });
    expect((await pg`select count(*)::int as n from read_calls where id = 'off-1'`)[0]!.n).toBe(0);            // вызова нет — деньги не считаются
    expect(await L.calls.openCall(open(j, "ok-1"))).toEqual({ ok: true, again: true });                         // ответ на прошлый open потерялся — тот же вызов
    expect(await L.calls.openCall(open(j, "sub-1", { path: "subscription" }))).toEqual({ ok: true, again: false });   // подписка не затронута
    expect(await L.calls.closeCall("ok-1", { ok: true, usd: 0.1 })).toMatchObject({ state: "settled" });        // идущий вызов закрывается как всегда
    await L.sw.setPaidRead(false, "", "директор");
    expect(await L.calls.openCall(open(j, "off-1", { key: "kx" }))).toEqual({ ok: true, again: false });
  });

  it("ручка вызовов: рубильник виден воркеру кодом api_off (и дому, и запасному — одна ручка)", async () => {
    const j = await leased();
    await L.sw.setPaidRead(true, "стоп", "владелец");
    const r = await L.callRoute.POST(new Request("http://app/api/trial/worker/call", {
      method: "POST", headers: { "content-type": "application/json", authorization: `Bearer ${TOKEN}` },
      body: JSON.stringify({ op: "open", ...open(j, "r-1", { transition: true }) }),
    }));
    expect(await r.json()).toMatchObject({ ok: false, code: "api_off" });
  });

  it("внутренняя ручка рубильника: без токена 403; с токеном — поставить, прочитать, снять", async () => {
    const req = (method: string, body?: unknown, token: string | null = INTERNAL) => new Request("http://app/api/internal/read-switch", {
      method, headers: { "content-type": "application/json", ...(token ? { "x-internal-token": token } : {}) }, ...(body ? { body: JSON.stringify(body) } : {}),
    });
    expect((await L.switchRoute.GET(req("GET", undefined, null))).status).toBe(403);
    expect((await L.switchRoute.POST(req("POST", { paidOff: true, reason: "x", by: "y" }, "bad-token"))).status).toBe(403);
    expect(await (await L.switchRoute.POST(req("POST", { paidOff: true, reason: "нет денег", by: "директор" }))).json()).toMatchObject({ ok: true, off: true, reason: "нет денег", by: "директор" });
    expect(await (await L.switchRoute.GET(req("GET"))).json()).toMatchObject({ off: true });
    expect((await L.switchRoute.POST(req("POST", { paidOff: "да" }))).status).toBe(400);                         // не булево — не принимаем
    await L.switchRoute.POST(req("POST", { paidOff: false, by: "директор" }));
    expect((await L.sw.getPaidRead()).off).toBe(false);
  });

  // ── 2. тревоги ────────────────────────────────────────────────────────────────────────────────────────────────
  it("тревог нет, когда всё спокойно: дом на связи, задание свежее, вызовов нет", async () => {
    await seen("dev-home", 5);
    await waiting(30);
    expect(await codes()).toEqual([]);
  });

  it("дом молчит дольше срока — тревога; запасной вне дома дом не заменяет; ведёт долгое задание (аренда) — не молчит", async () => {
    await seen("dev-home", 10 * 60);
    await seen("rezerv-cpu1", 5);
    expect(await codes()).toEqual(["dom_molchit"]);
    await seen("dev-home", 2 * 60);
    expect(await codes()).toEqual([]);                                                                          // молчит 2 мин < 5 мин
    await seen("dev-home", 30 * 60);
    const j = await leased();                                                                                   // свой воркер w1 держит живую аренду — но это не dev-home
    expect(j.id).toBeTruthy();
    expect(await codes()).toEqual(["dom_molchit"]);
    await pg`update trial_jobs set worker_id = 'dev-home'`;                                                     // аренда у дома жива — дом «на связи»
    expect(await codes()).toEqual([]);
  });

  it("лист ждёт дольше срока без чтения — тревога; есть вызов чтения — нет; queue — только после 23 ч с запасом", async () => {
    await seen("dev-home", 5);
    const a = await waiting(10 * 60);
    expect(await codes()).toEqual(["zhdet_bez_chteniya"]);
    await call(a, "c-a", "settled");
    expect(await codes()).toEqual([]);
    await pg`delete from trial_jobs`;
    await waiting(5 * 3600, "queue");
    expect(await codes()).toEqual([]);                                                                          // queue 5 ч — это норма
    await waiting(23 * 3600 + 15 * 60, "queue");
    expect(await codes()).toEqual(["zhdet_bez_chteniya"]);
    const t = (await L.alarms.readAlarms())[0]!.text;
    expect(t).toContain("1");                                                                                   // сколько ждёт
  });

  it("доля «нет денег» и «лимит шлюза» за час: порог 30 % при минимуме 5 вызовов", async () => {
    await seen("dev-home", 5);
    const j = await leased();
    for (let i = 0; i < 4; i++) await call(j.id, `ok-${i}`, "settled", { usd: 0.1 });
    await call(j.id, "bad-0", "failed", { code: "api_no_money" });
    await call(j.id, "bad-1", "failed", { code: "api_server" });                                                // другой код — в долю не входит
    expect(await codes()).toEqual([]);                                                                          // 1 из 6 — мало
    await call(j.id, "bad-2", "failed", { code: "api_rate_limit" });
    await call(j.id, "bad-3", "failed", { code: "api_no_money" });                                              // 3 из 8 = 37 % ≥ 30 %
    const a = (await L.alarms.readAlarms()).find((x) => x.code === "api_dolya")!;
    expect(a.text).toContain("нет денег");
    await pg`delete from read_calls where id like 'bad-%'`;
    await call(j.id, "bad-9", "failed", { code: "api_no_money" });                                              // 1 из 5 — мало
    expect(await codes()).toEqual([]);
    await pg`delete from read_calls`;
    for (let i = 0; i < 3; i++) await call(j.id, `x-${i}`, "failed", { code: "api_no_money" });                 // 3 из 3, но меньше минимума 5
    expect(await codes()).toEqual([]);
    await pg`update read_calls set opened_at = now() - interval '3 hours'`;
    for (let i = 0; i < 5; i++) await call(j.id, `y-${i}`, "failed", { code: "api_rate_limit", ago: 200 });     // вне окна часа
    expect(await codes()).toEqual([]);
  });

  it("потерянный вызов: открыт и не закрыт дольше срока — помечается lost и даёт тревогу; свежий открытый — нет", async () => {
    await seen("dev-home", 5);
    const j = await leased();
    await call(j.id, "fresh", "sent", { ago: 3 });
    expect(await codes()).toEqual([]);
    await call(j.id, "old", "sent", { ago: 20 });
    expect(await codes()).toEqual(["poteryannye"]);
    const sent: string[] = [];
    await L.alarms.flushReadAlarms(async (t) => { sent.push(t); return true; });
    expect((await pg`select state from read_calls where id = 'old'`)[0]!.state).toBe("lost");                  // метка «потерян» ставится и без нового open
    expect((await pg`select state from read_calls where id = 'fresh'`)[0]!.state).toBe("sent");
    expect(sent).toHaveLength(1);
  });

  it("отправка: один раз на вид за срок; не ушло — повторим; сняли причину — тишина", async () => {
    await seen("dev-home", 30 * 60);
    const sent: string[] = [];
    const ok = async (t: string) => { sent.push(t); return true; };
    const r1 = await L.alarms.flushReadAlarms(ok);
    expect(r1.sent).toEqual(["dom_molchit"]);
    expect((await L.alarms.flushReadAlarms(ok)).sent).toEqual([]);                                              // срок 6 ч не прошёл
    expect(sent).toHaveLength(1);
    expect(sent[0]).toContain("Чтение планов");
    await pg`update read_alarm_sent set sent_at = now() - interval '7 hours' where code = 'dom_molchit'`;
    expect((await L.alarms.flushReadAlarms(ok)).sent).toEqual(["dom_molchit"]);                                 // прошёл срок — напоминаем
    await pg`delete from read_alarm_sent`;
    const fail = await L.alarms.flushReadAlarms(async () => false);
    expect(fail.sent).toEqual([]);
    expect((await L.alarms.flushReadAlarms(ok)).sent).toEqual(["dom_molchit"]);                                 // отправка не удалась — метки нет, повтор на следующем круге
    await seen("dev-home", 1);
    expect((await L.alarms.flushReadAlarms(ok)).raised).toEqual([]);
  });

  // ── 3. расходы ────────────────────────────────────────────────────────────────────────────────────────────────
  it("расходы за сутки: вызовы и деньги по источнику, сбои и потери; void и старше суток не считаются; рубильник виден", async () => {
    const j = await leased();
    await call(j.id, "a1", "settled", { usd: 0.25 });
    await call(j.id, "a2", "settled", { usd: 0.5 });
    await call(j.id, "a3", "failed", { code: "api_no_money", usd: null });
    await call(j.id, "a4", "lost", { ago: 30 });
    await call(j.id, "s1", "settled", { path: "subscription", usd: 0 });
    await call(j.id, "v1", "void");
    await call(j.id, "old", "settled", { usd: 9, ago: 60 * 30 });
    await L.sw.setPaidRead(true, "стоп", "директор");
    const s = await L.spend.readSpend();
    expect(s).toMatchObject({ hours: 24, calls: 5, failed: 1, lost: 1, paidOff: true });
    expect(s.usd).toBeCloseTo(0.75, 4);
    expect(s.bySource.api).toMatchObject({ calls: 4 });
    expect(s.bySource.api.usd).toBeCloseTo(0.75, 4);
    expect(s.bySource.subscription).toMatchObject({ calls: 1, usd: 0 });
    expect(s.errors).toEqual({ api_no_money: 1 });
    expect(typeof s.at).toBe("number");
  });

  it("чтение по подписке тоже в учёте: запись path=subscription с токенами без денег; отказ без учётки — void; тот же запрос потом идёт на API; в расходах видно «подписка / API»", async () => {
    const j = await leased();
    expect(await L.calls.openCall(open(j, "sub-a", { path: "subscription", key: "kk" }))).toEqual({ ok: true, again: false });
    expect(await L.calls.closeCall("sub-a", { ok: true, tokensIn: 1200, tokensOut: 340 })).toMatchObject({ state: "settled" });
    expect(await L.calls.openCall(open(j, "sub-b", { path: "subscription", key: "kk2" }))).toEqual({ ok: true, again: false });
    expect(await L.calls.closeCall("sub-b", { ok: false, errorCode: "sub_no_account", requestSent: false })).toMatchObject({ state: "void" });
    expect(await L.calls.openCall(open(j, "sub-c", { path: "subscription", key: "kk3" }))).toEqual({ ok: true, again: false });
    expect(await L.calls.closeCall("sub-c", { ok: false, errorCode: "sub_limit" })).toMatchObject({ state: "failed" });
    expect(await L.calls.openCall(open(j, "api-c", { path: "api", key: "kk3", transition: true }))).toEqual({ ok: true, again: false });   // подписка отказала — тот же запрос на API
    expect(await L.calls.closeCall("api-c", { ok: true, usd: 0.3, tokensIn: 900, tokensOut: 100 })).toMatchObject({ state: "settled" });
    const s = await L.spend.readSpend();
    expect(s.bySource.subscription).toMatchObject({ calls: 2, usd: 0 });                                       // void не считается
    expect(s.bySource.api.calls).toBe(1);
    expect(s.usd).toBeCloseTo(0.3, 4);
    expect(s.errors).toEqual({ sub_limit: 1, sub_no_account: 1 });                                              // коды видны и у void: «нет учёток» — тоже сигнал
    const [r] = await pg`select path, tokens_in, tokens_out, usd from read_calls where id = 'sub-a'`;
    expect([r!.path, r!.tokens_in, r!.tokens_out, r!.usd]).toEqual(["subscription", 1200, 340, null]);
  });

  it("внутренняя ручка расходов: без токена 403, с токеном — тот же итог", async () => {
    const j = await leased();
    await call(j.id, "a1", "settled", { usd: 0.4 });
    const get = (t: string | null) => L.spendRoute.GET(new Request("http://app/api/internal/read-spend", { headers: t ? { "x-internal-token": t } : {} }));
    expect((await get(null)).status).toBe(403);
    expect((await get("bad-token-xx")).status).toBe(403);
    expect(await (await get(INTERNAL)).json()).toMatchObject({ ok: true, calls: 1, hours: 24 });
  });
});
