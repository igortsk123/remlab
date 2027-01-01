import { PgDialect } from "drizzle-orm/pg-core";
import type { SQL } from "drizzle-orm";
import { describe, expect, it, beforeAll, afterAll, afterEach, vi } from "vitest";
import { promises as fs } from "node:fs";
import path from "node:path";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z4378 (доделка к Z3092, M4 «Товары»): право на выгрузку CSV проверяем на САМОЙ ручке `GET /api/admin/magaziny/[mid]/tovary.csv`, а не только по ссылке в экране.
// Право у ручки одно — «владелец, вошедший в Админ» (cookie `lk_admin`, подпись ключа владельца, срок, вход не отозван); всем остальным — 404, как у остальных /api/admin.
// Проверяем: владелец — 200 и настоящий CSV (BOM, «;», шапка, строки как в списке того же фильтра); без входа, подделка, ЧУЖИЕ настоящие входы кабинета партнёра
// (владелец компании, его сотрудник, сотрудник другой компании — у них своя cookie `lk_partner`), перепутанные имена cookie и отозванный вход («Выйти») — 404 и ни байта CSV.
// Гоняется только при TEST_DATABASE_URL (пустая база; нужна одна таблица отозванных входов), иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const KEY = "o".repeat(40);
const CSV_URL = "/api/admin/magaziny/900001/tovary.csv";

describe.skipIf(!URL)("Товары: выгрузка CSV — право на ручку (real postgres)", () => {
  let dbLock: TrialDbLock | undefined;
  let admin: typeof import("@/lib/admin/session");
  let lk: typeof import("@/lib/lk/session");
  let csv: typeof import("@/app/api/admin/magaziny/[mid]/tovary.csv/route");
  let tovary: typeof import("@/app/api/admin/magaziny/[mid]/tovary/route");
  const prev = { dir: process.env.CATALOG_SNAPSHOT_DIR, key: process.env.TRIAL_OWN_KEY, db: process.env.DATABASE_URL };

  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    const pg = (await import("postgres")).default(URL!, { max: 1, onnotice: () => undefined });
    try {
      await pg.unsafe(await fs.readFile(path.join(process.cwd(), "db/init/082-admin-revoked-sessions.sql"), "utf8"));
    } finally {
      await pg.end();
    }
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = KEY;
    process.env.CATALOG_SNAPSHOT_DIR = path.join(process.cwd(), "tests/fixtures/magaziny");
    admin = await import("@/lib/admin/session");
    lk = await import("@/lib/lk/session");
    csv = await import("@/app/api/admin/magaziny/[mid]/tovary.csv/route");
    tovary = await import("@/app/api/admin/magaziny/[mid]/tovary/route");
  }, TRIAL_DB_LOCK_WAIT_MS);
  afterAll(async () => {
    for (const [k, v] of [["CATALOG_SNAPSHOT_DIR", prev.dir], ["TRIAL_OWN_KEY", prev.key], ["DATABASE_URL", prev.db]] as const) {
      if (v === undefined) delete process.env[k];
      else process.env[k] = v;
    }
    await dbLock?.release();
  });

  let n = 0;
  // у ручки тесный потолок выгрузок с адреса — каждому запросу свой адрес, чтобы проверять право, а не лимит
  const get = (p: string, cookie?: string) => {
    n += 1;
    const headers: Record<string, string> = { "x-forwarded-for": `10.44.${Math.floor(n / 250)}.${(n % 250) + 1}` };
    if (cookie) headers.cookie = cookie;
    return new Request(`https://x.test${p}`, { headers });
  };
  const mid = { params: Promise.resolve({ mid: "900001" }) };
  const ownerCookie = (now = Date.now()) => `${admin.ADMIN_COOKIE}=${admin.signAdminToken(now)!}`;
  const lkCookie = (staffId: number) => `${lk.LK_COOKIE}=${lk.signLkToken(staffId, Date.now())!}`;
  const noCsv = async (r: Response) => {
    expect(r.status).toBe(404);
    expect(r.headers.get("content-type") ?? "").not.toMatch(/csv/);
    expect(r.headers.get("content-disposition")).toBeNull();
    expect(await r.text()).not.toContain("Артикул");
  };

  it("владелец: 200 и настоящий CSV — BOM, «;», шапка, имя файла, строки как в списке того же фильтра", async () => {
    const q = "?sostoyanie=ne_goden";
    const list = (await (await tovary.GET(get(`/api/admin/magaziny/900001/tovary${q}`, ownerCookie()), mid)).json()) as { naideno: number; items: { id: string }[] };
    expect(list.naideno).toBeGreaterThan(0);
    const r = await csv.GET(get(CSV_URL + q, ownerCookie()), mid);
    expect(r.status).toBe(200);
    expect(r.headers.get("content-type")).toBe("text/csv; charset=utf-8");
    expect(r.headers.get("content-disposition")).toMatch(/^attachment; filename="tovary-[A-Za-z0-9._-]+-\d{4}-\d{2}-\d{2}\.csv"$/);
    const bytes = new Uint8Array(await r.arrayBuffer());             // r.text() съедает BOM — смотрим байты
    expect([...bytes.slice(0, 3)]).toEqual([0xef, 0xbb, 0xbf]);
    const lines = new TextDecoder("utf-8", { ignoreBOM: false }).decode(bytes).split("\r\n");
    expect(lines.pop()).toBe("");
    expect(lines[0]).toBe("Название;Артикул;Цена, ₽;Наличие;Состояние;Причина или замечание;Ссылка в магазине;Код");
    expect(lines.length - 1).toBe(list.naideno);
    expect(lines.slice(1).map((l) => l.split(";").pop()).sort()).toEqual(list.items.map((i) => i.id).sort());
  });

  it("без входа и с подделанной cookie владельца — 404, файла нет", async () => {
    const forged = `${admin.ADMIN_COOKIE}=1800000000000.${"0".repeat(64)}`;
    for (const c of [undefined, "", forged]) await noCsv(await csv.GET(get(CSV_URL, c), mid));
  });

  it("просроченный вход владельца (подпись настоящая, срок вышел) — 404", async () => {
    await noCsv(await csv.GET(get(CSV_URL, ownerCookie(Date.now() - admin.ADMIN_TTL_MS - 60_000)), mid));
  });

  it("настоящие входы кабинета партнёра (владелец компании, сотрудник, сотрудник чужой компании) права на выгрузку не дают", async () => {
    // у них своя cookie `lk_partner` с подписью кабинета: она верная, но это не вход в Админ
    for (const staffId of [1, 2, 77]) await noCsv(await csv.GET(get(CSV_URL, lkCookie(staffId)), mid));
    // и вместе с настоящей cookie партнёра — по-прежнему только «Админ» решает
    await noCsv(await csv.GET(get(CSV_URL, `${lkCookie(1)}; ${admin.ADMIN_COOKIE}=1800000000000.${"0".repeat(64)}`), mid));
  });

  it("перепутанные cookie: токен Админа под именем кабинета и токен кабинета под именем Админа — 404", async () => {
    await noCsv(await csv.GET(get(CSV_URL, `${lk.LK_COOKIE}=${admin.signAdminToken(Date.now())!}`), mid));
    await noCsv(await csv.GET(get(CSV_URL, `${admin.ADMIN_COOKIE}=${lk.signLkToken(1, Date.now())!}`), mid));
  });

  afterEach(() => {
    vi.restoreAllMocks();      // подмена запроса живёт только внутри своего теста
  });

  it("сбой базы при проверке отозванных входов — доступ ЗАКРЫТ (404, ни байта CSV), а не открыт; когда база вернулась — тот же вход выгружает (Z4397)", async () => {
    // Таблицу общей базы НЕ трогаем (в общем CI соседние файлы читают и пишут её параллельно): падает только запрос к `admin_revoked_sessions`, остальные идут как были.
    // Так выглядит недоступная база для проверки отозванных входов; вход владельца при этом настоящий и не отозван.
    const sqlMod = await import("@/lib/trial/sql");
    const real = sqlMod.rows;
    const cookie = ownerCookie(Date.now() + 2000);
    expect((await csv.GET(get(CSV_URL, cookie), mid)).status, "до сбоя — 200").toBe(200);
    const spy = vi.spyOn(sqlMod, "rows").mockImplementation(async (q: SQL) => {
      if (new PgDialect().sqlToQuery(q).sql.includes("admin_revoked_sessions")) throw new Error("база недоступна (подмена в тесте Z4397)");
      return real(q);
    });
    await noCsv(await csv.GET(get(CSV_URL, cookie), mid));
    expect((await tovary.GET(get("/api/admin/magaziny/900001/tovary", cookie), mid)).status, "список товаров при сбое — тоже закрыт").toBe(404);
    expect(await admin.adminTokenLive(cookie.split("=")[1], Date.now() + 2000)).toBe(false);
    expect(spy.mock.calls.length, "подмена сработала на запросе к таблице отозванных").toBeGreaterThan(0);
    vi.restoreAllMocks();
    expect((await csv.GET(get(CSV_URL, cookie), mid)).status, "база вернулась — тот же вход снова открывает").toBe(200);
  });

  it("владелец вышел (вход отозван) — та же cookie больше не выгружает; новый вход — выгружает", async () => {
    const now = Date.now() + 1000;                                   // свой токен: другие проверки не задеваем
    const cookie = ownerCookie(now);
    expect((await csv.GET(get(CSV_URL, cookie), mid)).status).toBe(200);
    expect(await admin.revokeAdminToken(admin.signAdminToken(now), now)).toBe(true);
    await noCsv(await csv.GET(get(CSV_URL, cookie), mid));
    expect((await csv.GET(get(CSV_URL, ownerCookie(now + 5000)), mid)).status).toBe(200);
  });
});
