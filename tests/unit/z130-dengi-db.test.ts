import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z130, находки 1–2 (директор 28.12): деньги в «Админ» на НАСТОЯЩЕЙ Postgres, через ручки (route-level, это и есть «e2e Админа»):
//   1) «оплачено» — только по найденному счёту партнёра, иначе отказ invoice_required;
//   2) корректировка и пакет выше порога — сообщение владельцу в служебный бот; суточный потолок ручных начислений (скользящие 24 ч, все партнёры вместе);
//   3) в каждой строке admin_audit_log — «кто»: маска телефона входа этой сессии; миграция 089 — только новая колонка.
// Гоняется только при TEST_DATABASE_URL, иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const KEY = "o".repeat(40);
const N = "Z130 ";   // имена наших партнёров — по ним чистим
const PHONE = "79001234567";

type Lib = {
  list: typeof import("@/app/api/admin/partners/route");
  pack: typeof import("@/app/api/admin/partners/[id]/package/route");
  nach: typeof import("@/app/api/admin/partners/[id]/nachisleniya/route");
  dostup: typeof import("@/app/api/admin/partners/[id]/dostup/route");
  predely: typeof import("@/app/api/admin/partners/[id]/predely/route");
  session: typeof import("@/lib/admin/session");
  phone: typeof import("@/lib/lk/phone");
  dengi: typeof import("@/lib/admin/dengi");
  db: typeof import("@/lib/db");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;

const withPhone = (phone = PHONE) => `${L.session.ADMIN_COOKIE}=${L.session.signAdminToken(Date.now(), process.env, phone)!}`;
const noPhone = () => `${L.session.ADMIN_COOKIE}=${L.session.signAdminToken(Date.now())!}`;
const post = (url: string, body: unknown, cookie: string) =>
  new Request(`https://x.test${url}`, { method: "POST", headers: { "content-type": "application/json", cookie }, body: JSON.stringify(body) });
const ctx = (id: string) => ({ params: Promise.resolve({ id }) });
const setPack = (id: string, body: unknown, cookie = withPhone()) => L.pack.POST(post(`/api/admin/partners/${id}/package`, body, cookie), ctx(id));
const nach = (id: string, body: unknown, cookie = withPhone()) => L.nach.POST(post(`/api/admin/partners/${id}/nachisleniya`, body, cookie), ctx(id));
const add = (body: unknown, cookie = withPhone()) => L.list.POST(post("/api/admin/partners", body, cookie));

async function partner(id: string, size = 10) {
  await pg`insert into partners (id, name, mode) values (${id}, ${N + id}, 'test')`;
  await pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${id}, 'test', ${size})`;
}
const invoice = async (id: string, qty: number, unit = 130) =>
  Number((await pg`insert into partner_topup_requests (partner_id, qty, unit_rub, sum_rub, invoice_no) values (${id}, ${qty}, ${unit}, ${qty * unit}, ${"Т-" + qty}) returning id`)[0]!.id);
const sum = async (id: string) => Number((await pg`select coalesce(sum(qty), 0)::int as n from partner_limit_ledger where partner_id = ${id}`)[0]!.n);
const audit = (id: string) => pg`select action, actor, detail from admin_audit_log where partner_id = ${id} order by id`;

describe.skipIf(!URL)("Z130 деньги в «Админ»: счёт обязателен, порог, суточный потолок, «кто» (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = KEY;
    process.env.PARTNER_API = "1";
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
      list: await import("@/app/api/admin/partners/route"),
      pack: await import("@/app/api/admin/partners/[id]/package/route"),
      nach: await import("@/app/api/admin/partners/[id]/nachisleniya/route"),
      dostup: await import("@/app/api/admin/partners/[id]/dostup/route"),
      predely: await import("@/app/api/admin/partners/[id]/predely/route"),
      session: await import("@/lib/admin/session"),
      phone: await import("@/lib/lk/phone"),
      dengi: await import("@/lib/admin/dengi"),
      db: await import("@/lib/db"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    const ids = (await pg`select id from partners where name like ${N + "%"}`).map((r) => r.id as string);
    if (!ids.length) return;
    await pg`delete from admin_audit_log where partner_id = any(${ids})`;
    await pg`delete from partner_topup_requests where partner_id = any(${ids})`;
    await pg`delete from partner_webhook_outbox where partner_id = any(${ids})`;
    await pg`delete from partner_limit_ledger where partner_id = any(${ids})`;
    await pg`delete from partners where id = any(${ids})`;
  };
  // сообщения владельцу ловим подменой fetch (служебный бот: LEADS_ADMIN_TG_*), в сеть ничего не уходит
  const sent: { url: string; text: string }[] = [];
  const realFetch = globalThis.fetch;
  beforeEach(async () => {
    await clean();
    sent.length = 0;
    process.env.LEADS_ADMIN_TG_TOKEN = "test-token-not-real";
    process.env.LEADS_ADMIN_TG_CHAT_ID = "42";
    globalThis.fetch = vi.fn(async (u: unknown, init?: { body?: string }) => {
      sent.push({ url: String(u), text: String(JSON.parse(init?.body ?? "{}").text ?? "") });
      return new Response(JSON.stringify({ ok: true, result: { message_id: 1 } }), { headers: { "content-type": "application/json" } });
    }) as unknown as typeof fetch;
  });
  afterEach(() => {
    globalThis.fetch = realFetch;
    delete process.env.LEADS_ADMIN_TG_TOKEN;
    delete process.env.LEADS_ADMIN_TG_CHAT_ID;
  });
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });
  const settle = () => new Promise((r) => setTimeout(r, 60));

  // ───────── 1. «оплачено» только по счёту ─────────
  it("№1: «оплачено» без счёта — 400 invoice_required, ничего не записано; со счётом партнёра — зачтено по цене счёта", async () => {
    await partner("z130-a", 10);
    for (const body of [{ size: 60, vid: "paid" }, { size: 60, vid: "paid", invoiceId: null }, { size: 60, vid: "paid", invoiceId: "x" }]) {
      const r = await setPack("z130-a", body);
      expect(r.status, JSON.stringify(body)).toBeGreaterThanOrEqual(400);
      expect(r.status).toBeLessThan(500);
      expect((await r.json()).error).toMatch(/invoice_required|invoice_not_found|bad_invoice/);
    }
    expect(await sum("z130-a")).toBe(10);
    expect(await audit("z130-a")).toHaveLength(0);
    const inv = await invoice("z130-a", 50, 149);
    const ok = await setPack("z130-a", { size: 60, vid: "paid", invoiceId: inv });
    expect(await ok.json()).toMatchObject({ ok: true, delta: 50, kind: "paid" });
    expect(Number((await pg`select price_rub from partner_limit_ledger where partner_id = 'z130-a' and kind = 'paid'`)[0]!.price_rub)).toBe(149);
  });

  it("№1: новый партнёр с видом «оплачено» не создаётся (счетов у него нет); «тест» и «компенсация» — создаются", async () => {
    const r = await add({ name: N + "платный новый", size: 100, vid: "paid" });
    expect(r.status).toBe(400);
    expect(await r.json()).toEqual({ error: "invoice_required" });
    expect(await pg`select 1 from partners where name = ${N + "платный новый"}`).toHaveLength(0);
    expect((await add({ name: N + "тест новый", size: 100, vid: "test" })).status).toBe(201);
    expect((await add({ name: N + "комп новый", size: 100, vid: "comp" })).status).toBe(201);
  });

  it("№1: «Оплата пришла» в «Начисления» без счёта и по чужому/закрытому счёту — отказ, остаток не меняется", async () => {
    await partner("z130-b", 10);
    await partner("z130-c", 10);
    const other = await invoice("z130-c", 100);
    for (const body of [{ action: "paid" }, { action: "paid", invoiceId: null, paidOn: "2026-12-20", payNo: "1" }, { action: "paid", invoiceId: other, paidOn: "2026-12-20", payNo: "1" }]) {
      const r = await nach("z130-b", body);
      expect(r.status, JSON.stringify(body)).toBeGreaterThanOrEqual(400);
      expect(r.status).toBeLessThan(500);
    }
    expect(await sum("z130-b")).toBe(10);
    expect((await audit("z130-b")).filter((a) => a.action === "partner.paid")).toHaveLength(0);
  });

  // ───────── 3. «кто» в журнале ─────────
  it("№3: в каждой строке журнала — маска телефона входа; полный номер нигде не лежит", async () => {
    const mask = L.phone.maskPhone(PHONE);
    expect(mask).toContain("***");
    await partner("z130-w", 10);
    expect((await setPack("z130-w", { size: 40, vid: "test" })).status).toBe(200);
    expect((await nach("z130-w", { action: "adjust", qty: 5, reason: "поправка по заявке" })).status).toBe(200);
    expect((await L.dostup.POST(post("/api/admin/partners/z130-w/dostup", { stopped: true, reason: "проверка по просьбе владельца" }, withPhone()), ctx("z130-w"))).status).toBe(200);
    expect((await L.dostup.POST(post("/api/admin/partners/z130-w/dostup", { stopped: false }, withPhone()), ctx("z130-w"))).status).toBe(200);
    const created = await (await add({ name: N + "создан", size: 10, vid: "test" })).json();
    const rows = [...(await audit("z130-w")), ...(await audit(created.id))];
    expect(rows.map((r) => r.action)).toEqual(expect.arrayContaining(["partner.package", "partner.adjust", "partner.stop", "partner.resume", "partner.create"]));
    for (const r of rows) expect(r.actor, r.action).toBe(mask);
    expect(JSON.stringify(rows)).not.toContain("9001234567");
    expect((await pg`select count(*)::int as n from admin_audit_log where partner_id like 'z130-%' and actor is null`)[0]!.n).toBe(0);
  });

  it("№3: два разных входа — две разные маски; старая cookie без телефона — «вход без телефона»", async () => {
    await partner("z130-x", 10);
    await nach("z130-x", { action: "adjust", qty: 1, reason: "первый вход" }, withPhone("79001234567"));
    await nach("z130-x", { action: "adjust", qty: 1, reason: "второй вход" }, withPhone("79117654321"));
    await nach("z130-x", { action: "adjust", qty: 1, reason: "старая cookie" }, noPhone());
    const who = (await audit("z130-x")).map((r) => r.actor);
    expect(new Set(who).size).toBe(3);
    expect(who[2]).toBe(L.session.ACTOR_UNKNOWN);
  });

  it("№3: миграция 089 — повтор безопасен, прежние строки журнала остаются как были (actor пустой), удалений нет", async () => {
    await partner("z130-m", 10);
    await pg`insert into admin_audit_log (action, partner_id, detail) values ('partner.old', 'z130-m', '{"k":1}'::jsonb)`;
    const sqlText = await fs.readFile(path.join(process.cwd(), "db/init/089-admin-audit-actor.sql"), "utf8");
    await pg.unsafe(sqlText);
    await pg.unsafe(sqlText);
    const row = (await audit("z130-m"))[0]!;
    expect(row).toMatchObject({ action: "partner.old", actor: null, detail: { k: 1 } });
    expect(sqlText).not.toMatch(/\b(drop|delete|truncate)\b/i);
  });

  // ───────── 2. порог → сообщение владельцу ─────────
  it("№2: корректировка ровно на порог — тихо; на порог+1 вверх и вниз — сообщение владельцу с маской, без полного номера и без ключа в тексте", async () => {
    const { alertQty } = L.dengi.porogi();
    await partner("z130-n", alertQty + 100);
    expect((await nach("z130-n", { action: "adjust", qty: alertQty, reason: "ровно порог" })).status).toBe(200);
    await settle();
    expect(sent).toHaveLength(0);
    expect((await nach("z130-n", { action: "adjust", qty: alertQty + 1, reason: "выше порога" })).status).toBe(200);
    expect((await nach("z130-n", { action: "adjust", qty: -(alertQty + 1), reason: "вниз выше порога" })).status).toBe(200);
    await settle();
    expect(sent).toHaveLength(2);
    for (const m of sent) {
      expect(m.url).toContain("/sendMessage");
      expect(m.text).toContain(L.phone.maskPhone(PHONE));
      expect(m.text).toContain("корректировка");
      expect(m.text).not.toContain("9001234567");
      expect(m.text).not.toContain("test-token-not-real");
    }
  });

  it("№2: пакет выше порога (тест/компенсация) и первый пакет нового партнёра — сообщение; «оплачено» по счёту и малая добавка — нет", async () => {
    await partner("z130-p", 10);
    expect((await setPack("z130-p", { size: 10 + 600, vid: "comp" })).status).toBe(200);   // +600
    await settle();
    expect(sent.map((m) => m.text).join("\n")).toContain("пакет");
    expect(sent).toHaveLength(1);
    expect((await setPack("z130-p", { size: 10 + 600 + 20, vid: "test" })).status).toBe(200);   // +20 — малая
    expect((await add({ name: N + "большой первый", size: 700, vid: "test" })).status).toBe(201);
    await settle();
    expect(sent).toHaveLength(2);
    expect(sent[1]!.text).toContain("первый пакет нового партнёра");
  });

  it("№2: нет служебного бота (нет токена) — начисление проходит, журнал записан, ничего не падает", async () => {
    delete process.env.LEADS_ADMIN_TG_TOKEN;
    await partner("z130-q", 10);
    expect((await nach("z130-q", { action: "adjust", qty: 700, reason: "без бота" })).status).toBe(200);
    await settle();
    expect(sent).toHaveLength(0);
    expect((await audit("z130-q")).map((a) => a.action)).toEqual(["partner.adjust"]);
  });

  // ───────── 2. суточный потолок ─────────
  it("№2: суточный потолок — сверх него 409 daily_limit с числами, ничего не записано; уменьшение и «оплачено» по счёту потолок не трогают", async () => {
    const { dailyQty } = L.dengi.porogi();
    await partner("z130-d", 10);
    // уже начислено сегодня рукой почти до потолка — одной строкой журнала (как будто сделано раньше)
    const used0 = await L.dengi.handCredited24h(L.db.db());
    const fill = dailyQty - used0 - 100;
    expect(fill).toBeGreaterThan(0);
    await pg`insert into admin_audit_log (action, partner_id, detail, actor) values ('partner.adjust', 'z130-d', ${JSON.stringify({ qty: fill, reason: "ранее" })}::text::jsonb, 'раньше')`;
    const over = await nach("z130-d", { action: "adjust", qty: 101, reason: "сверх потолка" });
    expect(over.status).toBe(409);
    expect(await over.json()).toEqual({ error: "daily_limit", used: used0 + fill, max: dailyQty });
    expect(await sum("z130-d")).toBe(10);
    const overPack = await setPack("z130-d", { size: 10 + 101, vid: "comp" });
    expect(overPack.status).toBe(409);
    expect((await overPack.json()).error).toBe("daily_limit");
    expect((await add({ name: N + "сверх потолка", size: 101, vid: "test" })).status).toBe(409);
    expect(await pg`select 1 from partners where name = ${N + "сверх потолка"}`).toHaveLength(0);
    // ровно до потолка — можно
    expect((await nach("z130-d", { action: "adjust", qty: 100, reason: "ровно до потолка" })).status).toBe(200);
    // уменьшение потолок не трогает
    expect((await nach("z130-d", { action: "adjust", qty: -5, reason: "минус при полном потолке" })).status).toBe(200);
    // «оплачено» по счёту — ограничено счётом, не потолком
    const inv = await invoice("z130-d", 3000);
    expect((await setPack("z130-d", { size: 10 + 3000, vid: "paid", invoiceId: inv })).status).toBe(200);
  });

  it("№2: два окна одновременно не проскакивают мимо потолка: из двух запросов на 60 % потолка проходит один", async () => {
    const { dailyQty } = L.dengi.porogi();
    await partner("z130-e", 10);
    const used0 = await L.dengi.handCredited24h(L.db.db());
    const each = Math.floor(((dailyQty - used0) * 6) / 10);
    expect(each).toBeGreaterThan(0);
    const rs = await Promise.all([
      nach("z130-e", { action: "adjust", qty: each, reason: "одновременно раз" }),
      nach("z130-e", { action: "adjust", qty: each, reason: "одновременно два" }),
    ]);
    expect(rs.map((r) => r.status).sort()).toEqual([200, 409]);
    expect(await sum("z130-e")).toBe(10 + each);
  });

  it("№2: потолок сам сдвигается — запись старше суток в сумму не входит", async () => {
    const { dailyQty } = L.dengi.porogi();
    await partner("z130-f", 10);
    await pg`insert into admin_audit_log (action, partner_id, detail, actor, at) values ('partner.adjust', 'z130-f', ${JSON.stringify({ qty: dailyQty * 5 })}::text::jsonb, 'вчера', now() - interval '25 hours')`;
    expect((await nach("z130-f", { action: "adjust", qty: 10, reason: "после суток" })).status).toBe(200);
  });
});
