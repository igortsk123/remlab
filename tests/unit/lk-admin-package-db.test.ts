import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Окна «Пакет партнёра» и «Добавить партнёра» на НАСТОЯЩЕЙ Postgres (T-20261223-lk-dizajn, кадры 8б, 8в): только владелец, в журнал идёт разница
// с выданным (через topup), двойной клик = одно пополнение, меньше выданного — отказ, одно письмо на пополнение, новый партнёр с понятным кодом.
// Гоняется только при TEST_DATABASE_URL, иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const KEY = "o".repeat(40);
const N = "ЛКТ ";   // имена наших партнёров — по ним чистим

type Lib = {
  list: typeof import("@/app/api/admin/partners/route");
  pack: typeof import("@/app/api/admin/partners/[id]/package/route");
  session: typeof import("@/lib/admin/session");
  limit: typeof import("@/lib/partner-api/limit");
  pkg: typeof import("@/lib/admin/package");
  db: typeof import("@/lib/db");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;

const owner = () => `${L.session.ADMIN_COOKIE}=${L.session.signAdminToken(Date.now())!}`;
const post = (url: string, body: unknown, cookie?: string) =>
  new Request(`https://x.test${url}`, { method: "POST", headers: { "content-type": "application/json", ...(cookie ? { cookie } : {}) }, body: JSON.stringify(body) });
const setPack = (id: string, body: unknown, cookie = owner()) => L.pack.POST(post(`/api/admin/partners/${id}/package`, body, cookie), { params: Promise.resolve({ id }) });
const add = (body: unknown, cookie = owner()) => L.list.POST(post("/api/admin/partners", body, cookie));

async function partner(id: string, o: { size: number; used?: number; mode?: "test" | "live"; email?: string }) {
  await pg`insert into partners (id, name, mode, email) values (${id}, ${N + id}, ${o.mode ?? "test"}, ${o.email ?? null})`;
  await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${id}, ${o.mode === "live" ? "paid" : "test"}, ${o.size}, ${o.mode === "live" ? 120 : null})`;
  if (o.used) await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) select ${id}, 'reserve', -1, ${id + "-j"} || g from generate_series(1, ${o.used}) g`;
}
// Z130: «оплачено» зачитывается только по счёту партнёра — заводим открытый счёт на qty планировок по unit ₽
const invoice = async (id: string, qty: number, unit: number) => Number((await pg`insert into partner_topup_requests (partner_id, qty, unit_rub, sum_rub, invoice_no) values (${id}, ${qty}, ${unit}, ${qty * unit}, ${"Т-" + qty}) returning id`)[0]!.id);
const ledger = (id: string) => pg`select kind, qty, price_rub::float as price, note from partner_limit_ledger where partner_id = ${id} order by id`;
const sum = async (id: string) => Number((await pg`select coalesce(sum(qty), 0)::int as n from partner_limit_ledger where partner_id = ${id}`)[0]!.n);

describe.skipIf(!URL)("админка: пакет партнёра (real postgres)", () => {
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
      session: await import("@/lib/admin/session"),
      limit: await import("@/lib/partner-api/limit"),
      pkg: await import("@/lib/admin/package"),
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
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("без входа владельца оба POST отвечают 404 и ничего не меняют", async () => {
    await partner("lkt-a", { size: 10 });
    expect((await setPack("lkt-a", { size: 250 }, "")).status).toBe(404);
    expect((await setPack("lkt-a", { size: 250 }, "lk_admin=1800000000000." + "0".repeat(64))).status).toBe(404);
    expect((await add({ name: N + "новый", size: 10, vid: "test" }, "")).status).toBe(404);
    expect(await sum("lkt-a")).toBe(10);
    expect(await pg`select 1 from partners where name = ${N + "новый"}`).toHaveLength(0);
  });

  it("чужой Origin (даже с входом владельца) — 403 и ничего не меняется; свой Origin и запрос без Origin проходят", async () => {
    await partner("lkt-o", { size: 10 });
    const evil = { origin: "https://evil.example" };
    const withOrigin = (url: string, body: unknown, h: Record<string, string>) =>
      new Request(`https://x.test${url}`, { method: "POST", headers: { "content-type": "application/json", cookie: owner(), ...h }, body: JSON.stringify(body) });
    const id = "lkt-o";
    expect((await L.pack.POST(withOrigin(`/api/admin/partners/${id}/package`, { size: 250, vid: "test" }, evil), { params: Promise.resolve({ id }) })).status).toBe(403);
    expect((await L.list.POST(withOrigin("/api/admin/partners", { name: N + "чужой", size: 10, vid: "test" }, evil))).status).toBe(403);
    expect(await sum(id)).toBe(10);
    expect(await pg`select 1 from partners where name = ${N + "чужой"}`).toHaveLength(0);
    expect((await L.pack.POST(withOrigin(`/api/admin/partners/${id}/package`, { size: 250, vid: "test" }, { origin: "https://x.test" }), { params: Promise.resolve({ id }) })).status).toBe(200);
  });

  it("8б: тест 10, использовано 3 → размер 250: в журнал одна запись на разницу (240, платная, цена по объёму добавки — 130), остаток 247, партнёр — боевой, запись в журнале действий", async () => {
    await partner("lkt-b", { size: 10, used: 3 });
    const inv = await invoice("lkt-b", 240, 130);
    const r = await setPack("lkt-b", { size: 250, lowMail: true, vid: "paid", invoiceId: inv });
    expect(r.status).toBe(200);
    expect(await r.json()).toMatchObject({ ok: true, size: 250, remaining: 247, kind: "paid", delta: 240 });
    const rowsL = await ledger("lkt-b");
    expect(rowsL.filter((x) => x.kind === "paid")).toEqual([{ kind: "paid", qty: 240, price: 130, note: "по счёту № Т-240, +240" }]);
    expect(await sum("lkt-b")).toBe(247);
    expect((await pg`select mode from partners where id = 'lkt-b'`)[0]!.mode).toBe("live");
    const a = await pg`select action, detail from admin_audit_log where partner_id = 'lkt-b'`;
    expect(a).toHaveLength(1);
    expect(a[0]).toMatchObject({ action: "partner.package", detail: { size: 250, issued: 10, delta: 240, kind: "paid", lowMail: true } });
  });

  it("без выбора вида пополнения размер не растёт: 400 bad_vid, в журнал ничего; размер без изменения вид не требует", async () => {
    await partner("lkt-v", { size: 10 });
    for (const vid of [undefined, "", "PAID", "платно", 5]) {
      const r = await setPack("lkt-v", { size: 250, vid });
      expect(r.status, String(vid)).toBe(400);
      expect(await r.json()).toEqual({ error: "bad_vid" });
    }
    expect(await sum("lkt-v")).toBe(10);
    expect((await add({ name: N + "без вида", size: 10 })).status).toBe(400);
    expect(await pg`select 1 from partners where name = ${N + "без вида"}`).toHaveLength(0);
    expect((await setPack("lkt-v", { size: 10, lowMail: false })).status).toBe(200);
  });

  it("двойной клик: два запроса одновременно на тот же размер — одно пополнение", async () => {
    await partner("lkt-c", { size: 10, used: 2 });
    const inv = await invoice("lkt-c", 90, 130);
    const [r1, r2] = await Promise.all([setPack("lkt-c", { size: 100, vid: "paid", invoiceId: inv }), setPack("lkt-c", { size: 100, vid: "paid", invoiceId: inv })]);
    expect([r1.status, r2.status]).toEqual([200, 200]);
    expect((await ledger("lkt-c")).filter((x) => x.kind === "paid")).toHaveLength(1);
    expect(await sum("lkt-c")).toBe(98);   // 100 − 2 использовано
    const ds = [(await r1.json()).delta, (await r2.json()).delta].sort((x, y) => x - y);
    expect(ds).toEqual([0, 90]);
  });

  it("меньше выданного — 409 below_issued с числом, в журнал ничего; тот же размер — только переключатель письма", async () => {
    await partner("lkt-d", { size: 250, used: 4, mode: "live" });
    const r = await setPack("lkt-d", { size: 100 });
    expect(r.status).toBe(409);
    expect(await r.json()).toEqual({ error: "below_issued", issued: 250 });
    expect(await ledger("lkt-d")).toHaveLength(1 + 4);
    const same = await setPack("lkt-d", { size: 250, lowMail: false, vid: "paid" });
    expect(await same.json()).toMatchObject({ ok: true, delta: 0, remaining: 246 });
    expect(await ledger("lkt-d")).toHaveLength(1 + 4);
    expect((await pg`select low_mail from partners where id = 'lkt-d'`)[0]!.low_mail).toBe(false);
  });

  it("до 100 — тестовое пополнение без цены и режим остаётся «тест»; плохой размер и нет партнёра — отказы", async () => {
    await partner("lkt-e", { size: 10 });
    const r = await setPack("lkt-e", { size: 50, vid: "test" });
    expect(await r.json()).toMatchObject({ kind: "test", delta: 40, remaining: 50 });
    expect((await ledger("lkt-e")).at(-1)).toEqual({ kind: "test", qty: 40, price: null, note: "тест, +40" });
    expect((await pg`select mode from partners where id = 'lkt-e'`)[0]!.mode).toBe("test");
    for (const bad of [0, -3, 2.5, "10", null, 100001]) expect((await setPack("lkt-e", { size: bad, vid: "test" })).status, String(bad)).toBe(400);
    expect((await setPack("lkt-net", { size: 10, vid: "test" })).status).toBe(404);
  });

  it("одно сообщение на порог после пополнения: после нового пополнения «хватит менее чем на 14 дней» и «истёк» снова доходят до исходящих по одному", async () => {
    await partner("lkt-f", { size: 10 });
    const reserve = (job: string) => L.db.db().transaction((tx) => L.limit.reserve(tx, "lkt-f", job));
    await reserve("f1"); await reserve("f2"); await reserve("f3"); await reserve("f4"); await reserve("f5");   // 10 → 5
    await reserve("f6"); await reserve("f7"); await reserve("f8");                                              // 5 → 2
    await reserve("f9");                                                                                        // 2 → 1
    await reserve("f10");                                                                                       // 1 → 0: «лимит истёк»; «мало» (при расходе 7 за 30 дней остаток 3 — менее чем на 14 суток) ушло на 7-м
    const types = async () => (await pg`select type from partner_webhook_outbox where partner_id = 'lkt-f' order by type`).map((x) => x.type);
    expect(await types()).toEqual(["limit.exhausted", "limit.low"]);
    await setPack("lkt-f", { size: 200, vid: "paid", invoiceId: await invoice("lkt-f", 190, 130) });   // +190, остаток 190
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) select 'lkt-f', 'reserve', -1, 'bulk' || g from generate_series(1, 126) g`;   // 190 → 64; расход за 30 дней 136
    await reserve("f11");   // 64 → 63: при расходе 137 за 30 дней хватит уже менее чем на 14 суток (было 64/4,57 ≥ 14)
    await reserve("f12");   // 63 → 62: уже ниже — второго сообщения на этот порог нет
    expect(await types()).toEqual(["limit.exhausted", "limit.low", "limit.low"]);
  });

  it("8в: новый партнёр — строка, первое пополнение, код из названия; тест 10 и платный 250; почта не обязательна и не попадает в журнал действий", async () => {
    const a = await add({ name: N + "Студия «Лофт»", email: " loft@example.ru ", size: 10, lowMail: true, vid: "test" });
    expect(a.status).toBe(201);
    const ja = await a.json();
    expect(ja).toMatchObject({ ok: true, size: 10, remaining: 10, kind: "test", delta: 10 });
    expect(ja.id).toMatch(/^lkt-studiya-loft$/);
    const rowA = (await pg`select mode, email, low_mail from partners where id = ${ja.id}`)[0]!;
    expect(rowA).toEqual({ mode: "test", email: "loft@example.ru", low_mail: true });
    // Z130 №1: у нового партнёра счетов нет — «оплачено» при создании отказ, партнёр не создаётся
    const noPay = await add({ name: N + "Платный", size: 250, lowMail: false, vid: "paid" });
    expect(noPay.status).toBe(400);
    expect(await noPay.json()).toEqual({ error: "invoice_required" });
    expect(await pg`select 1 from partners where name = ${N + "Платный"}`).toHaveLength(0);
    const b = await add({ name: N + "Компенсация", size: 250, lowMail: false, vid: "comp" });
    const jb = await b.json();
    expect(jb).toMatchObject({ kind: "comp", remaining: 250 });
    expect((await pg`select mode, email, low_mail from partners where id = ${jb.id}`)[0]).toEqual({ mode: "test", email: null, low_mail: false });
    expect((await ledger(jb.id)).filter((x) => x.kind === "comp")).toEqual([{ kind: "comp", qty: 250, price: null, note: "первый пакет" }]);
    const log = JSON.stringify(await pg`select detail from admin_audit_log where partner_id in (${ja.id}, ${jb.id})`);
    expect(log).not.toContain("@");
    expect(log).toContain('"hasEmail":true');
  });

  it("8в: то же название — 409 name_taken (в любом регистре); одинаковые коды у разных названий получают «-2»; два одновременных — один партнёр", async () => {
    expect((await add({ name: N + "Лофт", size: 10, vid: "test" })).status).toBe(201);
    const dup = await add({ name: (N + "лофт").toUpperCase(), size: 10, vid: "test" });
    expect(dup.status).toBe(409);
    expect(await dup.json()).toEqual({ error: "name_taken" });
    const ids = new Set<string>();
    for (const name of ["Дом+", "Дом-", "Дом"]) ids.add((await (await add({ name: N + name, size: 10, vid: "test" })).json()).id);
    expect([...ids].sort()).toEqual(["lkt-dom", "lkt-dom-2", "lkt-dom-3"]);
    const [x, y] = await Promise.all([add({ name: N + "Гонка", size: 10, vid: "test" }), add({ name: N + "Гонка", size: 10, vid: "test" })]);
    expect([x.status, y.status].sort()).toEqual([201, 409]);
    expect(await pg`select 1 from partners where name = ${N + "Гонка"}`).toHaveLength(1);
  });

  it("8в: проверки полей — короткое название, плохая почта, плохой размер; ничего не создаётся", async () => {
    const before = Number((await pg`select count(*)::int as n from partners`)[0]!.n);
    const cases: [unknown, string][] = [
      [{ name: "Я", size: 10 }, "bad_name"],
      [{ name: N + "ok", email: "не-почта", size: 10 }, "bad_email"],
      [{ name: N + "ok", size: 0 }, "bad_size"],
      [{ name: N + "ok", size: "10" }, "bad_size"],
    ];
    for (const [body, err] of cases) {
      const r = await add(body);
      expect(r.status, err).toBe(400);
      expect(await r.json()).toEqual({ error: err });
    }
    expect(Number((await pg`select count(*)::int as n from partners`)[0]!.n)).toBe(before);
  });

  it("Z152-n2: суточного потолка в окне пакета больше нет — поле dailyCap в теле запроса игнорируется, потолок не появляется, в журнале действий его нет", async () => {
    await partner("lkt-cap", { size: 10 });
    const cap = async () => (await pg`select daily_cap from partners where id = 'lkt-cap'`)[0]!.daily_cap;
    expect(await cap()).toBeNull();
    for (const dailyCap of [7, 0, -1, "7", null]) expect((await setPack("lkt-cap", { size: 10, dailyCap })).status, String(dailyCap)).toBe(200);
    expect(await cap()).toBeNull();
    const log = await pg`select detail from admin_audit_log where partner_id = 'lkt-cap' and action = 'partner.package' order by id`;
    expect(log.length).toBe(5);
    expect(log.some((r) => "dailyCap" in (r.detail as object))).toBe(false);
  });
});
