import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// «Пределы API» партнёра (Z139, владелец TG 5708) на НАСТОЯЩЕЙ Postgres: по умолчанию 40 / 10 / порог выключен; только админ меняет (404 без входа, 403 чужой Origin);
// плохие значения — 400 и ничего не меняется; «было → стало» в журнале; «null» = по умолчанию; ключей у партнёра не больше его предела.
// Гоняется только при TEST_DATABASE_URL, иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const KEY = "o".repeat(40);
const N = "ПРД ";

type Lib = {
  route: typeof import("@/app/api/admin/partners/[id]/predely/route");
  session: typeof import("@/lib/admin/session");
  keys: typeof import("@/lib/lk/keys");
  cab: typeof import("@/lib/lk/upload");
  up: typeof import("@/lib/partner-api/uploads");
  db: typeof import("@/lib/db");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;

const owner = () => `${L.session.ADMIN_COOKIE}=${L.session.signAdminToken(Date.now())!}`;
const ctx = (id: string) => ({ params: Promise.resolve({ id }) });
const get = (id: string, cookie = owner()) => L.route.GET(new Request(`https://x.test/api/admin/partners/${id}/predely`, { headers: cookie ? { cookie } : {} }), ctx(id));
const post = (id: string, body: unknown, cookie = owner(), origin?: string) =>
  L.route.POST(new Request(`https://x.test/api/admin/partners/${id}/predely`, {
    method: "POST", headers: { "content-type": "application/json", ...(cookie ? { cookie } : {}), ...(origin ? { origin } : {}) }, body: JSON.stringify(body),
  }), ctx(id));
const row = async (id: string) => (await pg`select api_concurrent, api_keys_max, api_rate10 from partners where id = ${id}`)[0]!;
const audit = (id: string) => pg`select detail from admin_audit_log where partner_id = ${id} and action = 'partner.predely' order by id`;

describe.skipIf(!URL)("админка: пределы API партнёра (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = KEY;
    process.env.PARTNER_API = "1";
    process.env.TRIAL_KEY_SECRET = Buffer.alloc(32, 7).toString("base64");   // Z177: приём из кабинета сохраняет ключ правки (канал lk редактируемый) — нужен секрет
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
      route: await import("@/app/api/admin/partners/[id]/predely/route"),
      session: await import("@/lib/admin/session"),
      keys: await import("@/lib/lk/keys"),
      cab: await import("@/lib/lk/upload"),
      up: await import("@/lib/partner-api/uploads"),
      db: await import("@/lib/db"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    const ids = (await pg`select id from partners where name like ${N + "%"}`).map((r) => r.id as string);
    if (!ids.length) return;
    await pg`delete from admin_audit_log where partner_id = any(${ids})`;
    await pg`delete from partner_keys where partner_id = any(${ids})`;
    await pg`delete from partners where id = any(${ids})`;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  const mk = (id: string) => pg`insert into partners (id, name, mode) values (${id}, ${N + id}, 'test')`;

  it("по умолчанию: 40 одновременных, 10 ключей, 600 запросов за 10 минут; свои значения пусты", async () => {
    await mk("prd-a");
    const r = await get("prd-a");
    expect(r.status).toBe(200);
    expect(await r.json()).toMatchObject({
      ok: true, own: { concurrent: null, keys: null, rate10: null }, now: { concurrent: 40, keys: 10, rate10: 600 }, defaults: { concurrent: 40, keys: 10, rate10: 600 }, activeKeys: 0,
    });
  });

  it("без входа владельца и с чужой подписью — 404 и ничего не меняется; чужой Origin — 403", async () => {
    await mk("prd-b");
    expect((await get("prd-b", "")).status).toBe(404);
    expect((await post("prd-b", { concurrent: 5, keys: 5, rate10: 5 }, "")).status).toBe(404);
    expect((await post("prd-b", { concurrent: 5, keys: 5, rate10: 5 }, "lk_admin=1800000000000." + "0".repeat(64))).status).toBe(404);
    expect((await post("prd-b", { concurrent: 5, keys: 5, rate10: 5 }, owner(), "https://evil.test")).status).toBe(403);
    expect(await row("prd-b")).toEqual({ api_concurrent: null, api_keys_max: null, api_rate10: null });
    expect(await audit("prd-b")).toHaveLength(0);
  });

  it("сохранение: значения лежат у партнёра, в журнале «было → стало»; те же значения повторно — без новой записи; null — по умолчанию", async () => {
    await mk("prd-c");
    const r = await post("prd-c", { concurrent: 7, keys: 3, rate10: 120 });
    expect(r.status).toBe(200);
    expect(await r.json()).toMatchObject({ own: { concurrent: 7, keys: 3, rate10: 120 }, now: { concurrent: 7, keys: 3, rate10: 120 } });
    expect(await row("prd-c")).toEqual({ api_concurrent: 7, api_keys_max: 3, api_rate10: 120 });
    expect((await post("prd-c", { concurrent: 7, keys: 3, rate10: 120 })).status).toBe(200);
    const a = await audit("prd-c");
    expect(a).toHaveLength(1);
    expect(a[0]!.detail).toEqual({ before: { concurrent: null, keys: null, rate10: null }, after: { concurrent: 7, keys: 3, rate10: 120 } });
    expect((await post("prd-c", { concurrent: " 8 ", keys: "4", rate10: "" })).status).toBe(200);   // окно шлёт строки
    expect(await row("prd-c")).toEqual({ api_concurrent: 8, api_keys_max: 4, api_rate10: null });
    const back = await post("prd-c", { concurrent: null, keys: "", rate10: null });
    expect(await back.json()).toMatchObject({ own: { concurrent: null, keys: null, rate10: null }, now: { concurrent: 40, keys: 10, rate10: 600 } });
    expect(await audit("prd-c")).toHaveLength(3);
  });

  it("плохие значения (0, дробь, текст, больше потолка, минус) — 400 bad_value, у партнёра прежнее; нет такого партнёра — 404", async () => {
    await mk("prd-d");
    await post("prd-d", { concurrent: 9, keys: 9, rate10: 9 });
    for (const bad of [{ concurrent: 0 }, { concurrent: 1.5 }, { concurrent: "abc" }, { concurrent: "1e3" }, { keys: "-2" }, { keys: true }, { concurrent: [] }, { concurrent: undefined }, { concurrent: 1001 }, { keys: -1 }, { keys: 1001 }, { rate10: 1_000_001 }, { rate10: 0 }]) {
      const r = await post("prd-d", { concurrent: 9, keys: 9, rate10: 9, ...bad });
      expect([r.status, ((await r.json()) as { error: string }).error]).toEqual([400, "bad_value"]);
    }
    expect(await row("prd-d")).toEqual({ api_concurrent: 9, api_keys_max: 9, api_rate10: 9 });
    expect((await post("prd-d", { concurrent: 1000, keys: 1000, rate10: 1_000_000 })).status).toBe(200);   // потолки включительно
    expect((await post("prd-net", { concurrent: 5, keys: 5, rate10: 5 })).status).toBe(404);
  });

  it("ключей не больше предела партнёра: по умолчанию 10; админ понизил до 2 — третий ключ «too_many»; повысил — снова можно; «Ключи API» видит keysMax", async () => {
    await mk("prd-e");
    for (let i = 0; i < 10; i++) expect((await L.keys.createKey("prd-e", `k${i}`)).ok).toBe(true);
    expect(await L.keys.createKey("prd-e", "лишний")).toEqual({ ok: false, error: "too_many" });
    expect((await L.keys.lkKeys("prd-e"))!.keysMax).toBe(10);
    await post("prd-e", { concurrent: null, keys: 12, rate10: null });
    expect((await L.keys.createKey("prd-e", "одиннадцатый")).ok).toBe(true);
    await mk("prd-f");
    await post("prd-f", { concurrent: null, keys: 2, rate10: null });
    expect((await L.keys.createKey("prd-f", "1")).ok).toBe(true);
    expect((await L.keys.createKey("prd-f", "2")).ok).toBe(true);
    expect(await L.keys.createKey("prd-f", "3")).toEqual({ ok: false, error: "too_many" });
    expect((await L.keys.lkKeys("prd-f"))!.keysMax).toBe(2);
  });

  it("загрузка из кабинета тоже упирается в предел партнёра: у партнёра с пределом 1 при занятом месте — 429 too_many_uploads до чтения файла; у партнёра без своего предела (40) — не отказ", async () => {
    await mk("prd-g");
    await mk("prd-h");
    await post("prd-g", { concurrent: 1, keys: null, rate10: null });
    const send = (id: string) => {
      const fd = new FormData();
      fd.append("file", new Blob([new Uint8Array(Buffer.from("не картинка"))]), "x.txt");
      return L.cab.cabinetUpload(new Request("https://x.test/api/lk/plans", { method: "POST", body: fd, headers: { origin: "https://x.test" } }), id);
    };
    const busy = L.up.takeUploadSlot("prd-g", 1)!;
    const busyH = L.up.takeUploadSlot("prd-h", 40)!;
    const r = await send("prd-g");
    expect([r.status, (r.body as { error: string }).error]).toEqual([429, "too_many_uploads"]);
    expect((await send("prd-h")).status).not.toBe(429);                                          // один занятый из 40 — места есть
    busy();
    expect((await send("prd-g")).status).not.toBe(429);                                          // место освободилось
    busyH();
  });
});
