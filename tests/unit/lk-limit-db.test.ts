import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// «Лимит» кабинета партнёра на НАСТОЯЩЕЙ Postgres (T-20261223-lk-dizajn, шаг 2): остаток из журнала, 14 дней, заявка на пополнение.
// Партнёр видит только своё; заявка одна открытая; админ пополнил пакет — заявка закрыта. Только при TEST_DATABASE_URL.

const tg: string[] = [];
vi.mock("@/lib/leads/tg", () => ({
  ADMIN_TG_TOKEN: () => "t",
  ADMIN_TG_CHAT: () => "1",
  tgSend: async (_t: string, _c: string, text: string) => {
    tg.push(text);
    return { message_id: 1 };
  },
}));

const URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const P = "lklm-";

type Lib = {
  limit: typeof import("@/app/api/lk/limit/route");
  request: typeof import("@/app/api/lk/limit/request/route");
  lk: typeof import("@/lib/lk/session");
  pkg: typeof import("@/lib/admin/package");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;

const ip = () => `203.0.113.${1 + Math.floor(Math.random() * 250)}`;
const get = (cookie: string | null) => L.limit.GET(new Request("https://x.test/api/lk/limit", { headers: cookie ? { cookie } : {} }));
const ask = (cookie: string | null, body: unknown, extra: Record<string, string> = {}) =>
  L.request.POST(new Request("https://x.test/api/lk/limit/request", { method: "POST", headers: { "content-type": "application/json", "x-forwarded-for": ip(), ...(cookie ? { cookie } : {}), ...extra }, body: JSON.stringify(body) }));

/** Партнёр с пакетом `size`, сотрудником и cookie входа. */
async function make(name: string, size: number): Promise<{ id: string; cookie: string }> {
  const id = `${P}${Date.now().toString(36)}${++n}`;   // счётчик частоты живёт в базе — у каждого прогона свои партнёры
  await pg`insert into partners (id, name, mode, email) values (${id}, ${name}, ${size >= 100 ? "live" : "test"}, ${`${id}@lklm-test.example`})`;
  if (size > 0) await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${id}, ${size >= 100 ? "paid" : "test"}, ${size}, ${size >= 100 ? 130 : null})`;
  const [s] = await pg`insert into partner_staff (partner_id, email, role) values (${id}, ${`${id}@lklm-test.example`}, 'admin') returning id`;
  return { id, cookie: `${L.lk.LK_COOKIE}=${L.lk.signLkToken(Number(s!.id), Date.now())!}` };
}
const spend = async (id: string, k: number, daysAgo = 0) => {
  for (let i = 0; i < k; i++) {
    const job = `${id}-job-${Math.random().toString(36).slice(2)}`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id, created_at) values (${id}, 'reserve', -1, ${job}, now() - ${daysAgo + " days"}::interval)`;
  }
};

describe.skipIf(!URL)("кабинет партнёра: лимит и заявка (real postgres)", () => {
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
      limit: await import("@/app/api/lk/limit/route"),
      request: await import("@/app/api/lk/limit/request/route"),
      lk: await import("@/lib/lk/session"),
      pkg: await import("@/lib/admin/package"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_topup_requests where partner_id like ${P + "%"}`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from admin_audit_log where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
    tg.length = 0;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("7 из 10: остаток из журнала, тестовый пакет, норма, порог письма 1; чужих данных и почты в ответе нет", async () => {
    const a = await make("Квартиры 24", 10);
    await spend(a.id, 3);
    const r = await get(a.cookie);
    expect(r.status).toBe(200);
    const txt = await r.text();
    const j = JSON.parse(txt);
    expect(j).toMatchObject({ name: "Квартиры 24", size: 10, remaining: 7, pack: "test", state: "active", lastTopup: 10, lowAt: 1, lowMail: true, mailSent: false, request: null });
    expect(txt).not.toContain("lklm-test.example");
    expect(j.days).toHaveLength(14);
    expect(j.days.at(-1).n).toBe(3);
    expect(j.days.slice(0, 13).every((x: { n: number }) => x.n === 0)).toBe(true);
  });

  it("1 из 10 — «мало», 0 из 10 — «лимит истёк»; возврат (refund) возвращает остаток", async () => {
    const a = await make("Мало", 10);
    await spend(a.id, 9);
    expect(((await (await get(a.cookie)).json()) as { state: string; remaining: number }).state).toBe("low");
    await spend(a.id, 1);
    const out = (await (await get(a.cookie)).json()) as { state: string; remaining: number };
    expect(out).toMatchObject({ state: "exhausted", remaining: 0 });
    const [job] = await pg`select job_id from partner_limit_ledger where partner_id = ${a.id} and kind = 'reserve' limit 1`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${a.id}, 'refund', 1, ${job!.job_id})`;
    expect(((await (await get(a.cookie)).json()) as { remaining: number; state: string })).toMatchObject({ remaining: 1, state: "low" });
  });

  it("14 дней: вчерашние и позавчерашние в своих днях; старше 14 дней в окно не входят; платный пакет — «paid»", async () => {
    const a = await make("Дни", 250);
    await spend(a.id, 2, 1);
    await spend(a.id, 5, 13);
    await spend(a.id, 4, 20);
    const j = (await (await get(a.cookie)).json()) as { pack: string; days: { n: number }[]; remaining: number };
    expect(j.pack).toBe("paid");
    expect(j.days).toHaveLength(14);
    expect(j.days[12]!.n).toBe(2);
    expect(j.days[0]!.n).toBe(5);
    expect(j.days.reduce((s, x) => s + x.n, 0)).toBe(7);
    expect(j.remaining).toBe(250 - 11);
  });

  it("нет сессии, чужой cookie, остановленный партнёр — 401; два партнёра видят только своё", async () => {
    const a = await make("Первый", 10);
    const b = await make("Второй", 100);
    await spend(a.id, 4);
    expect((await get(null)).status).toBe(401);
    expect((await get(`${L.lk.LK_COOKIE}=garbage`)).status).toBe(401);
    expect(((await (await get(a.cookie)).json()) as { name: string; remaining: number })).toMatchObject({ name: "Первый", remaining: 6 });
    expect(((await (await get(b.cookie)).json()) as { name: string; remaining: number })).toMatchObject({ name: "Второй", remaining: 100 });
    await pg`update partners set stopped = true where id = ${a.id}`;
    expect((await get(a.cookie)).status).toBe(401);
  });

  it("заявка: 250 × 120 = 30 000 считает сервер; администратору — сообщение с расчётом; в ответе и на экране — заявка", async () => {
    const a = await make("Заявщик", 10);
    const r = await ask(a.cookie, { qty: 250 });
    expect(r.status).toBe(200);
    expect(await r.json()).toEqual({ ok: true, qty: 250, sum: 30000, unit: 120 });
    const [row] = await pg`select qty, unit_rub, sum_rub, status, staff_id from partner_topup_requests where partner_id = ${a.id}`;
    expect(row).toMatchObject({ qty: 250, unit_rub: 120, sum_rub: 30000, status: "open" });
    expect(row!.staff_id).not.toBeNull();
    await vi.waitFor(() => expect(tg).toHaveLength(1));
    expect(tg[0]).toContain("Заявщик");
    expect(tg[0]).toMatch(/250\s+планировок × 120 ₽ = 30\s000 ₽/);
    const j = (await (await get(a.cookie)).json()) as { request: { qty: number; sum: number } | null; remaining: number };
    expect(j.request).toMatchObject({ qty: 250, sum: 30000 });
    expect(j.remaining).toBe(10);   // заявка остаток не трогает
    expect(Number((await pg`select count(*)::int as n from partner_limit_ledger where partner_id = ${a.id} and kind in ('test','paid')`)[0]!.n)).toBe(1);
  });

  it("сумма с экрана серверу не нужна: прислал только штуки; не число, ноль, дробь, больше предела — 400, заявки нет", async () => {
    const a = await make("Кривые", 10);
    for (const bad of [{ qty: "250" }, { qty: 0 }, { qty: -5 }, { qty: 1.5 }, { qty: 100001 }, { qty: null }, {}, { sum: 1 }]) expect((await ask(a.cookie, bad)).status).toBe(400);
    expect(Number((await pg`select count(*)::int as n from partner_topup_requests where partner_id = ${a.id}`)[0]!.n)).toBe(0);
    expect(tg).toHaveLength(0);
  });

  it("повторная заявка заменяет прежнюю: открытая одна; двойной клик — одна запись", async () => {
    const a = await make("Дважды", 10);
    await Promise.all([ask(a.cookie, { qty: 100 }), ask(a.cookie, { qty: 100 })]);
    expect(Number((await pg`select count(*)::int as n from partner_topup_requests where partner_id = ${a.id} and status = 'open'`)[0]!.n)).toBe(1);
    expect((await ask(a.cookie, { qty: 500 })).status).toBe(200);
    const rows = await pg`select qty, sum_rub from partner_topup_requests where partner_id = ${a.id}`;
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ qty: 500, sum_rub: 55000 });
  });

  it("админ пополнил пакет — заявка закрыта и с экрана пропала; без пополнения (размер не вырос) — остаётся", async () => {
    const a = await make("Закрытие", 10);
    await ask(a.cookie, { qty: 250 });
    expect((await L.pkg.setPackage(a.id, 10, true)).ok).toBe(true);   // размер тот же — ничего не добавилось
    expect(((await (await get(a.cookie)).json()) as { request: unknown }).request).not.toBeNull();
    const r = await L.pkg.setPackage(a.id, 260, true);
    expect(r).toMatchObject({ ok: true, delta: 250 });
    const j = (await (await get(a.cookie)).json()) as { request: unknown; remaining: number; size: number; pack: string; lastTopup: number };
    expect(j).toMatchObject({ request: null, remaining: 260, size: 260, pack: "paid", lastTopup: 250 });
    expect((await pg`select status, closed_at from partner_topup_requests where partner_id = ${a.id}`)[0]).toMatchObject({ status: "done" });
    expect((await ask(a.cookie, { qty: 100 })).status).toBe(200);   // новая заявка после закрытой — можно
  });

  it("заявка чужого партнёра не мешает и не видна; нет сессии — 401, чужой Origin — 403, заявка не создаётся", async () => {
    const a = await make("Свой", 10);
    const b = await make("Чужой", 10);
    await ask(b.cookie, { qty: 100 });
    expect(((await (await get(a.cookie)).json()) as { request: unknown }).request).toBeNull();
    expect((await ask(null, { qty: 100 })).status).toBe(401);
    expect((await ask(a.cookie, { qty: 100 }, { origin: "https://evil.example" })).status).toBe(403);
    expect(Number((await pg`select count(*)::int as n from partner_topup_requests where partner_id = ${a.id}`)[0]!.n)).toBe(0);
  });

  it("частота: шестая заявка за 10 минут — 429 с Retry-After", async () => {
    const a = await make("Частый", 10);
    for (let i = 0; i < 5; i++) expect((await ask(a.cookie, { qty: 100 + i })).status).toBe(200);
    const r = await ask(a.cookie, { qty: 300 });
    expect(r.status).toBe(429);
    expect(Number(r.headers.get("retry-after"))).toBeGreaterThan(0);
  });

  it("партнёр без пакета: размер 0, остаток 0 — экран показывает «пакет ещё не выдан»", async () => {
    const a = await make("Пустой", 0);
    expect(((await (await get(a.cookie)).json()) as { size: number; remaining: number; state: string })).toMatchObject({ size: 0, remaining: 0, state: "exhausted" });
  });
});
