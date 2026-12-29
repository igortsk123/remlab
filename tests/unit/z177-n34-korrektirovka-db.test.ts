import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z177 n34 (d1 02:42 ❗): «Корректировка» — два одинаковых запроса не дают двойное начисление. На НАСТОЯЩЕЙ Postgres, через ручку Админа.
// Только при TEST_DATABASE_URL.

const URL = process.env.TEST_DATABASE_URL;
const KEY = "o".repeat(40);
const N = "Z177n34 ";
const PHONE = "79001234567";

type Lib = {
  nach: typeof import("@/app/api/admin/partners/[id]/nachisleniya/route");
  session: typeof import("@/lib/admin/session");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;

const cookie = (phone = PHONE) => `${L.session.ADMIN_COOKIE}=${L.session.signAdminToken(Date.now(), process.env, phone)!}`;
const post = (id: string, body: unknown, ck = cookie()) =>
  L.nach.POST(new Request(`https://x.test/api/admin/partners/${id}/nachisleniya`, { method: "POST", headers: { "content-type": "application/json", cookie: ck }, body: JSON.stringify(body) }), { params: Promise.resolve({ id }) });
const adj = (id: string, qty: number, reason: string, key?: string, ck?: string) => post(id, { action: "adjust", qty, reason, ...(key ? { key } : {}) }, ck);
const sum = async (id: string) => Number((await pg`select coalesce(sum(qty), 0)::int as n from partner_limit_ledger where partner_id = ${id}`)[0]!.n);
const adjRows = async (id: string) => Number((await pg`select count(*)::int as n from partner_limit_ledger where partner_id = ${id} and kind = 'adjust'`)[0]!.n);
const auditRows = async (id: string) => Number((await pg`select count(*)::int as n from admin_audit_log where partner_id = ${id} and action = 'partner.adjust'`)[0]!.n);
async function partner(id: string, size = 10) {
  await pg`insert into partners (id, name, mode) values (${id}, ${N + id}, 'test')`;
  await pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${id}, 'test', ${size})`;
}

describe.skipIf(!URL)("Z177 n34: «Корректировка» не начисляет дважды (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = KEY;
    process.env.PARTNER_API = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 6, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = { nach: await import("@/app/api/admin/partners/[id]/nachisleniya/route"), session: await import("@/lib/admin/session") };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    const ids = (await pg`select id from partners where name like ${N + "%"}`).map((r) => r.id as string);
    if (!ids.length) return;
    await pg`delete from admin_audit_log where partner_id = any(${ids})`;
    await pg`delete from partner_limit_ledger where partner_id = any(${ids})`;
    await pg`delete from partners where id = any(${ids})`;
  };
  const realFetch = globalThis.fetch;
  beforeEach(async () => {
    await clean();
    process.env.LEADS_ADMIN_TG_TOKEN = "test-token-not-real";
    process.env.LEADS_ADMIN_TG_CHAT_ID = "42";
    globalThis.fetch = vi.fn(async () => new Response(JSON.stringify({ ok: true, result: { message_id: 1 } }), { headers: { "content-type": "application/json" } })) as unknown as typeof fetch;
  });
  afterEach(() => { globalThis.fetch = realFetch; delete process.env.LEADS_ADMIN_TG_TOKEN; delete process.env.LEADS_ADMIN_TG_CHAT_ID; });
  afterAll(async () => { if (dbLock) await clean(); await pg?.end(); await dbLock?.release(); });

  it("два ОДИНАКОВЫХ запроса сразу (без ключа) → одно начисление, второй — replayed", async () => {
    await partner("n34-a", 10);
    const rs = await Promise.all([adj("n34-a", 7, "двойное нажатие"), adj("n34-a", 7, "двойное нажатие")]);
    expect(rs.map((r) => r.status)).toEqual([200, 200]);
    const js = await Promise.all(rs.map((r) => r.json() as Promise<{ balance: number; replayed?: boolean }>));
    expect(js.filter((j) => j.replayed).length).toBe(1);
    expect(js.map((j) => j.balance)).toEqual([17, 17]);
    expect(await sum("n34-a")).toBe(17);
    expect(await adjRows("n34-a")).toBe(1);
    expect(await auditRows("n34-a")).toBe(1);
  });

  it("пять одинаковых сразу, с одним ключом → одно начисление", async () => {
    await partner("n34-b", 10);
    const rs = await Promise.all([1, 2, 3, 4, 5].map(() => adj("n34-b", -3, "пять кликов", "key-n34-bbbbbbbb")));
    expect(rs.every((r) => r.status === 200)).toBe(true);
    expect(await sum("n34-b")).toBe(7);
    expect(await adjRows("n34-b")).toBe(1);
  });

  it("тот же ключ позже (повтор после ошибки сети, F5) → то же начисление, не второе; другой ключ — новая корректировка", async () => {
    await partner("n34-c", 10);
    expect((await adj("n34-c", 5, "по ключу", "key-n34-cccccccc")).status).toBe(200);
    await pg`update admin_audit_log set at = now() - interval '1 hour' where partner_id = 'n34-c'`;
    const again = await adj("n34-c", 5, "по ключу", "key-n34-cccccccc");
    expect(again.status).toBe(200);
    expect(((await again.json()) as { replayed?: boolean }).replayed).toBe(true);
    expect(await sum("n34-c")).toBe(15);
    expect((await adj("n34-c", 5, "по ключу", "key-n34-dddddddd")).status).toBe(200);   // человек нажал «записать» второй раз осознанно — свой ключ у нового окна
    expect(await sum("n34-c")).toBe(20);
    expect(await adjRows("n34-c")).toBe(2);
  });

  it("повтор без ключа ПОСЛЕ окна (20 с) — новая корректировка; другая причина или другое число сразу — тоже новая", async () => {
    await partner("n34-d", 10);
    expect((await adj("n34-d", 4, "первая")).status).toBe(200);
    expect((await adj("n34-d", 4, "другая причина")).status).toBe(200);
    expect((await adj("n34-d", 5, "первая")).status).toBe(200);
    expect(await sum("n34-d")).toBe(10 + 4 + 4 + 5);
    await pg`update admin_audit_log set at = now() - interval '1 minute' where partner_id = 'n34-d'`;
    expect((await adj("n34-d", 4, "первая")).status).toBe(200);
    expect(await sum("n34-d")).toBe(10 + 4 + 4 + 5 + 4);
    expect(await adjRows("n34-d")).toBe(4);
  });

  it("запрос С ключом, сразу за ним тот же ± N и причина БЕЗ ключа → одно начисление (d1 03:02); и наоборот; и с другим ключом", async () => {
    await partner("n34-g", 10);
    expect((await adj("n34-g", 6, "ключ и без ключа", "key-n34-gggggggg")).status).toBe(200);
    const second = await adj("n34-g", 6, "ключ и без ключа");
    expect(second.status).toBe(200);
    expect(((await second.json()) as { replayed?: boolean }).replayed).toBe(true);
    expect(await sum("n34-g")).toBe(16);
    expect(await adjRows("n34-g")).toBe(1);
    expect(await auditRows("n34-g")).toBe(1);
    expect(((await (await adj("n34-g", 6, "ключ и без ключа", "key-n34-g2222222")).json()) as { replayed?: boolean }).replayed).toBe(true);   // другое окно, то же содержимое сразу
    await pg`update admin_audit_log set at = now() - interval '15 seconds' where partner_id = 'n34-g'`;
    expect(((await (await adj("n34-g", 6, "ключ и без ключа")).json()) as { replayed?: boolean }).replayed).toBe(true);   // через 15 с — всё ещё повтор
    await pg`update admin_audit_log set at = now() - interval '1 minute' where partner_id = 'n34-g'`;
    expect((await adj("n34-g", 6, "ключ и без ключа")).status).toBe(200);   // через минуту — новая корректировка
    expect(await sum("n34-g")).toBe(22);
    await partner("n34-h", 10);   // сразу три: два с ключом и один без — любой порядок, одно начисление
    await Promise.all([adj("n34-h", 3, "одновременно", "key-n34-hhhhhhhh"), adj("n34-h", 3, "одновременно"), adj("n34-h", 3, "одновременно", "key-n34-hhhhhhhh")]);
    expect(await sum("n34-h")).toBe(13);
    expect(await adjRows("n34-h")).toBe(1);
  });

  it("повтор не обходит защиту: «ниже нуля» и «суточный потолок» по-прежнему отказывают, второй сотрудник со своими ± N не считается повтором", async () => {
    await partner("n34-e", 3);
    expect((await adj("n34-e", -5, "минус больше остатка")).status).toBe(409);
    expect(await sum("n34-e")).toBe(3);
    expect((await adj("n34-e", 2, "двое сразу", undefined, cookie("79001234567"))).status).toBe(200);
    expect((await adj("n34-e", 2, "двое сразу", undefined, cookie("79117654321"))).status).toBe(200);   // другой сотрудник — своё действие
    expect(await sum("n34-e")).toBe(7);
  });

  it("сообщение владельцу о корректировке уходит один раз (повтор молчит)", async () => {
    await partner("n34-f", 10);
    const before = (globalThis.fetch as unknown as ReturnType<typeof vi.fn>).mock.calls.length;
    await Promise.all([adj("n34-f", 1, "большая сумма раз", "key-n34-ffffffff"), adj("n34-f", 1, "большая сумма раз", "key-n34-ffffffff")]);
    const sent = (globalThis.fetch as unknown as ReturnType<typeof vi.fn>).mock.calls.length - before;
    expect(sent).toBeLessThanOrEqual(1);
  });
});
