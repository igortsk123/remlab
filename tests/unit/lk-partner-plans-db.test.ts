import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// «Задания» кабинета партнёра на НАСТОЯЩЕЙ Postgres (T-20261223-lk-dizajn, правки 2 и 3 владельца, TG 5225): список со статусами и сроком тура,
// «Ваш номер», поиск, страницы по 20, «Снять публикацию». Партнёр видит только своё; чужое и несуществующее — одинаково 404; в ответе нет файлов,
// ключей и текста объявления. Срок тура партнёра — 365 дней от финального статуса (людей /try — 30). Только при TEST_DATABASE_URL.

const URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const P = "lkpl-";

type Lib = {
  list: typeof import("@/app/api/lk/plans/route");
  one: typeof import("@/app/api/lk/plans/[id]/route");
  lk: typeof import("@/lib/lk/session");
  tsql: typeof import("@/lib/trial/sql");
  repo: typeof import("@/lib/partner-api/repo");
  db: typeof import("@/lib/db");
  orm: typeof import("drizzle-orm");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;

const ip = () => `192.0.2.${1 + Math.floor(Math.random() * 250)}`;
const ctx = (id: string) => ({ params: Promise.resolve({ id }) });
const get = (cookie: string | null, qs = "") => L.list.GET(new Request(`https://x.test/api/lk/plans${qs}`, { headers: cookie ? { cookie } : {} }));
const call = (m: "PATCH" | "DELETE", cookie: string | null, id: string, body?: unknown, extra: Record<string, string> = {}) =>
  L.one[m](new Request(`https://x.test/api/lk/plans/${id}`, {
    method: m,
    headers: { "content-type": "application/json", "x-forwarded-for": ip(), ...(cookie ? { cookie } : {}), ...extra },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  }), ctx(id));

type View = { items: { id: string; short: string; yourNumber: string; label: string | null; status: string; tourUntil: string | null; daysLeft: number | null; canRevoke: boolean }[];
  total: number; page: number; pages: number; counts: Record<string, number>; exhausted: boolean };
const view = async (cookie: string, qs = ""): Promise<View> => (await get(cookie, qs)).json() as Promise<View>;

async function make(name: string, size = 10): Promise<{ id: string; cookie: string }> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email) values (${id}, ${name}, 'test', ${`${id}@lkpl-test.example`})`;
  if (size > 0) await pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${id}, 'test', ${size})`;
  const [s] = await pg`insert into partner_staff (partner_id, email, role) values (${id}, ${`${id}@lkpl-test.example`}, 'admin') returning id`;
  return { id, cookie: `${L.lk.LK_COOKIE}=${L.lk.signLkToken(Number(s!.id), Date.now())!}` };
}

/** Задание партнёра: `until` — через сколько дней результат перестанет открываться (минус — уже просрочен). */
async function job(partner: string, ref: string, o: { status?: string; until?: number | null; ageMin?: number; label?: string; revoked?: boolean; id?: string } = {}): Promise<string> {
  const id = o.id ?? `${P}${Math.random().toString(36).slice(2, 12)}${String(++n).padStart(5, "0")}`.slice(0, 22).padEnd(22, "x");
  await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, partner_ref, partner_label, created_at, result_expires_at, partner_revoked_at, listing_text)
    values (${id}, ${o.status ?? "done"}, 'image/png', 10, ${partner}, ${ref}, ${o.label ?? null}, now() - ${(o.ageMin ?? n) + " minutes"}::interval,
      ${o.until === undefined || o.until === null ? null : pg`now() + ${o.until * 24 * 60 + " minutes"}::interval`}, ${o.revoked ? pg`now()` : null}, 'СЕКРЕТНЫЙ ТЕКСТ ОБЪЯВЛЕНИЯ')`;
  return id;
}

describe.skipIf(!URL)("кабинет партнёра: задания (real postgres)", () => {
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
      list: await import("@/app/api/lk/plans/route"),
      one: await import("@/app/api/lk/plans/[id]/route"),
      lk: await import("@/lib/lk/session"),
      tsql: await import("@/lib/trial/sql"),
      repo: await import("@/lib/partner-api/repo"),
      db: await import("@/lib/db"),
      orm: await import("drizzle-orm"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from trial_jobs where partner_id like ${P + "%"} or id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("нет входа — 401; два партнёра не видят чужие задания; в ответе нет текста объявления, файлов и ключей", async () => {
    const a = await make("А");
    const b = await make("Б");
    const ja = await job(a.id, "ord-1", { until: 300 });
    await job(b.id, "ord-2", { until: 300 });
    expect((await get(null)).status).toBe(401);
    const r = await get(a.cookie);
    const txt = await r.text();
    const j = JSON.parse(txt) as View;
    expect(j.items.map((x) => x.id)).toEqual([ja]);
    expect(j.total).toBe(1);
    expect(txt).not.toMatch(/СЕКРЕТНЫЙ|input_path|edit_key|ord-2|lkpl-test\.example/);
    expect(j.items[0]).toMatchObject({ short: ja.slice(0, 6), yourNumber: "ord-1", label: null, status: "done", canRevoke: true });
  });

  it("«Номер задания» — наш (6 знаков); «Ваш номер» — свой текст, иначе номер из API; тур: дата и «осталось» считаются от срока результата", async () => {
    const a = await make("А");
    await job(a.id, "ord-7714", { until: 28 });
    await job(a.id, "ord-7715", { until: 12.5, label: "Квартира на Кирова" });
    const j = await view(a.cookie);
    const byRef = Object.fromEntries(j.items.map((x) => [x.yourNumber, x]));
    expect(byRef["ord-7714"]).toMatchObject({ status: "done", daysLeft: 28 });
    expect(byRef["Квартира на Кирова"]).toMatchObject({ label: "Квартира на Кирова", daysLeft: 13 });    // 12,5 дня — «осталось 13» (округление вверх)
    expect(new Date(byRef["ord-7714"]!.tourUntil!).getTime()).toBeGreaterThan(Date.now() + 27 * 86_400_000);
  });

  it("статусы и фильтры: «Готово» с просроченным результатом — «Истёк срок»; в работе = очередь + чтение; снятое — отдельно; числа на чипах", async () => {
    const a = await make("А");
    await job(a.id, "r-done", { until: 100 });
    await job(a.id, "r-gone", { until: -2 });                         // готово, срок вышел, уборка ещё не приходила
    await job(a.id, "r-q", { status: "queued", until: null });
    await job(a.id, "r-run", { status: "running", until: null });
    await job(a.id, "r-fail", { status: "failed", until: 300 });
    await job(a.id, "r-exp", { status: "expired", until: -10 });      // уже убрано уборкой
    await job(a.id, "r-rev", { status: "expired", until: -1, revoked: true });
    const all = await view(a.cookie);
    expect(Object.fromEntries(all.items.map((x) => [x.yourNumber, x.status]))).toEqual({
      "r-done": "done", "r-gone": "expired", "r-q": "queued", "r-run": "running", "r-fail": "failed", "r-exp": "expired", "r-rev": "revoked",
    });
    expect(all.counts).toEqual({ all: 7, done: 1, busy: 2, failed: 1, expired: 2 });
    const names = async (f: string) => (await view(a.cookie, `?status=${f}`)).items.map((x) => x.yourNumber).sort();
    expect(await names("done")).toEqual(["r-done"]);
    expect(await names("busy")).toEqual(["r-q", "r-run"]);
    expect(await names("failed")).toEqual(["r-fail"]);
    expect(await names("expired")).toEqual(["r-exp", "r-gone"]);
    // у «Истёк срок» дата есть (когда закрылся), «осталось» — нет; у «Снято» и «Ошибка» даты нет
    const exp = all.items.find((x) => x.yourNumber === "r-gone")!;
    expect(exp.tourUntil).not.toBeNull();
    expect(exp.canRevoke).toBe(false);
    expect(all.items.find((x) => x.yourNumber === "r-rev")).toMatchObject({ tourUntil: null, daysLeft: null, canRevoke: false });
    expect(all.items.find((x) => x.yourNumber === "r-fail")).toMatchObject({ tourUntil: null, canRevoke: false });
  });

  it("поиск: начало номера задания, кусок «Вашего номера» или номера из API без учёта регистра; % и _ — обычные знаки", async () => {
    const a = await make("А");
    // Номера заданий — свои, а не случайные: «начало номера» из 6 знаков при `lkpl-` + одного случайного знака совпадало у двух заданий
    // с вероятностью 1/36 и CI краснел («expected 2 to be 1», 25.12). Здесь начала заведомо разные.
    const j1 = await job(a.id, "ORD-7714", { until: 50, id: "lkpl-poisk-odin-xxxxxx" });
    await job(a.id, "ord-9001", { until: 50, label: "Дом_на %холме", id: "lkpl-poisk-dva-xxxxxxx" });
    const q = async (s: string) => (await view(a.cookie, `?q=${encodeURIComponent(s)}`)).items.length;
    expect(await q(j1.slice(0, 12))).toBe(1);   // начало номера задания (12 знаков — только первое)
    expect(await q("lkpl-poisk-")).toBe(2);   // общее начало — оба
    expect(await q("ord-77")).toBe(1);
    expect(await q("ORD-")).toBe(2);
    expect(await q("ДОМ_НА")).toBe(1);
    expect(await q("%")).toBe(1);
    expect(await q("_")).toBe(1);
    expect(await q("нет такого")).toBe(0);
    expect(await q("9001")).toBe(1);   // номер из API найден, даже когда на экране свой текст
  });

  it("страницы по 20: 45 заданий — 3 страницы, свежие сверху; страница за пределом — последняя", async () => {
    const a = await make("А");
    for (let i = 0; i < 45; i++) await job(a.id, `bulk-${String(i).padStart(2, "0")}`, { until: 100, ageMin: 1000 - i });
    const p1 = await view(a.cookie);
    expect(p1).toMatchObject({ total: 45, pages: 3, page: 1 });
    expect(p1.items).toHaveLength(20);
    expect(p1.items[0]!.yourNumber).toBe("bulk-44");
    expect((await view(a.cookie, "?page=3")).items).toHaveLength(5);
    expect(await view(a.cookie, "?page=99")).toMatchObject({ page: 3 });
  });

  it("«Ваш номер»: правка и очистка; слишком длинный, с < > — 400; чужое и несуществующее — 404; чужой Origin — 403; без входа — 401", async () => {
    const a = await make("А");
    const b = await make("Б");
    const id = await job(a.id, "ord-1", { until: 50 });
    expect((await call("PATCH", a.cookie, id, { label: "  Заказ   5 " })).status).toBe(200);
    expect((await view(a.cookie)).items[0]).toMatchObject({ yourNumber: "Заказ 5", label: "Заказ 5" });
    expect((await call("PATCH", a.cookie, id, { label: "" })).status).toBe(200);
    expect((await view(a.cookie)).items[0]).toMatchObject({ yourNumber: "ord-1", label: null });
    expect((await call("PATCH", a.cookie, id, { label: "x".repeat(65) })).status).toBe(400);
    expect((await call("PATCH", a.cookie, id, { label: "<script>" })).status).toBe(400);
    expect((await call("PATCH", a.cookie, id, {})).status).toBe(400);
    expect((await call("PATCH", b.cookie, id, { label: "чужое" })).status).toBe(404);
    expect((await call("PATCH", a.cookie, "net-takogo-zadaniya-1", { label: "x" })).status).toBe(404);
    expect((await call("PATCH", a.cookie, "../etc", { label: "x" })).status).toBe(404);
    expect((await call("PATCH", a.cookie, id, { label: "x" }, { origin: "https://evil.example" })).status).toBe(403);
    expect((await call("PATCH", null, id, { label: "x" })).status).toBe(401);
    const [row] = await pg`select partner_label from trial_jobs where id = ${id}`;
    expect(row!.partner_label).toBeNull();
  });

  it("«Снять»: готовое задание закрывается сразу (результат стёрт, статус «Снято»), лимит не возвращается, повтор и не готовое — 409, чужое — 404", async () => {
    const a = await make("А");
    const b = await make("Б");
    const id = await job(a.id, "ord-1", { until: 300 });
    const queued = await job(a.id, "ord-2", { status: "queued", until: null });
    await pg`update trial_jobs set result = '{"rooms":[1]}'::jsonb, input_hash = 'h' where id = ${id}`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${a.id}, 'reserve', -1, ${id})`;
    const before = (await pg`select coalesce(sum(qty), 0)::int as s from partner_limit_ledger where partner_id = ${a.id}`)[0]!.s;
    expect((await call("DELETE", b.cookie, id)).status).toBe(404);                  // чужое
    expect((await call("DELETE", a.cookie, queued)).status).toBe(409);               // не готово
    expect((await call("DELETE", a.cookie, "net-takogo-zadaniya-1")).status).toBe(404);
    expect((await call("DELETE", null, id)).status).toBe(401);
    expect((await call("DELETE", a.cookie, id, undefined, { origin: "https://evil.example" })).status).toBe(403);
    expect((await pg`select status from trial_jobs where id = ${id}`)[0]!.status).toBe("done");   // отказы ничего не тронули
    expect((await call("DELETE", a.cookie, id)).status).toBe(200);
    const [r] = await pg`select status, result, input_hash, partner_revoked_at, result_expires_at <= now() as closed from trial_jobs where id = ${id}`;
    expect(r).toMatchObject({ status: "expired", result: null, input_hash: null, closed: true });
    expect(r!.partner_revoked_at).not.toBeNull();
    expect((await pg`select coalesce(sum(qty), 0)::int as s from partner_limit_ledger where partner_id = ${a.id}`)[0]!.s).toBe(before);
    expect((await call("DELETE", a.cookie, id)).status).toBe(409);                   // повтор
    // для API партнёра результата больше нет
    expect(await L.repo.partnerJobResult(a.id, id)).toMatchObject({ status: "expired", result: null });
    const j = await view(a.cookie);
    expect(j.items.find((x) => x.id === id)).toMatchObject({ status: "revoked", tourUntil: null, canRevoke: false });
    expect(j.counts).toMatchObject({ all: 2, done: 0, busy: 1, expired: 0 });
  });

  it("красная полоса «Лимит истёк»: пакет был и кончился — да; остаток есть или пакета не выдавали — нет", async () => {
    const a = await make("А", 2);
    await job(a.id, "x", { until: 5 });
    expect((await view(a.cookie)).exhausted).toBe(false);
    for (const k of [1, 2]) await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${a.id}, 'reserve', -1, ${`${a.id}-j${k}`})`;
    expect((await view(a.cookie)).exhausted).toBe(true);
    const none = await make("Без пакета", 0);
    expect((await view(none.cookie)).exhausted).toBe(false);
  });

  it("срок тура: у задания партнёра результат и файл живут 365 дней от финального статуса, у человека /try — 30", async () => {
    const a = await make("А");
    const mine = await job(a.id, "t-1", { status: "running", until: null });
    const human = `${P}human${String(++n).padStart(5, "0")}`.padEnd(22, "x");
    await pg`insert into trial_jobs (id, status, input_mime, input_bytes) values (${human}, 'running', 'image/png', 10)`;
    const { sql } = L.orm;
    for (const id of [mine, human]) await L.db.db().execute(sql`update trial_jobs set status = 'done', ${L.tsql.terminalSet()} where id = ${id}`);
    const days = async (id: string, col: "result_expires_at" | "expires_at") =>
      Number((await pg.unsafe(`select extract(epoch from (${col} - now())) / 86400 as d from trial_jobs where id = '${id}'`))[0]!.d);
    expect(await days(mine, "result_expires_at")).toBeCloseTo(365, 1);
    expect(await days(mine, "expires_at")).toBeCloseTo(365, 1);
    expect(await days(human, "result_expires_at")).toBeCloseTo(30, 1);
    expect(await days(human, "expires_at")).toBeCloseTo(30, 1);
  });
});
