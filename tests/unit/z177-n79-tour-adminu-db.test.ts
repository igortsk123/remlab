import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z177-n79 (владелец TG 689): «Открыть тур» в «Админ → Загрузки». Вошедший сотрудник открывает тур, пока ссылка покупателя «не активирована»;
// покупателю — по-прежнему заглушка; обход ссылку не активирует и не гасит. На настоящем Postgres.
const URL = process.env.TEST_DATABASE_URL;
const P = "n79-";
const ID = P + "done00000000000000";   // 22 знака — вид номера задания
const KEY = "K".repeat(22);

let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let cookie: string;
let L: {
  zag: typeof import("@/app/api/admin/zagruzki/[id]/tour/route");
  tour: typeof import("@/app/try/[id]/tour/[[...path]]/route");
  session: typeof import("@/lib/admin/session");
};

const zag = (id: string, c: string | null = cookie) => L.zag.GET(new Request(`https://x.test/api/admin/zagruzki/${id}/tour`, { headers: c ? { cookie: c } : {} }), { params: Promise.resolve({ id }) });
const tour = (id: string, c: string | null = null) => L.tour.GET(new Request(`https://x.test/try/${id}/tour`, { headers: c ? { cookie: c } : {} }), { params: Promise.resolve({ id }) });
const rebuilds = async () => Number((await pg`select count(*)::int as n from trial_rebuilds where job_id = ${ID}`)[0]!.n);
const audit = () => pg`select action, actor, detail from admin_audit_log where action = 'admin.tour_open' and detail->>'job' = ${ID.slice(0, 6)}`;

describe.skipIf(!URL)("Z177-n79: «Открыть тур» для сотрудника (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = "k".repeat(40);
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      zag: await import("@/app/api/admin/zagruzki/[id]/tour/route"),
      tour: await import("@/app/try/[id]/tour/[[...path]]/route"),
      session: await import("@/lib/admin/session"),
    };
    cookie = `${L.session.ADMIN_COOKIE}=${L.session.signAdminToken(Date.now(), process.env, "79001112233")!}`;
  }, TRIAL_DB_LOCK_WAIT_MS);
  const clean = async () => { await pg`delete from trial_jobs where id like ${P + "%"}`; await pg`delete from admin_audit_log where action = 'admin.tour_open' and detail->>'job' = ${ID.slice(0, 6)}`; };
  beforeEach(async () => {
    await clean();
    const { editKeyHash } = await import("@/lib/trial/edit-key");
    await pg`insert into trial_jobs (id, status, input_mime, input_bytes, edit_key_hash) values (${ID}, 'done', 'image/png', 10, ${editKeyHash(KEY)})`;
  });
  afterAll(async () => { if (dbLock) await clean(); await pg?.end(); await dbLock?.release(); });

  it("не вошёл — 401 и в журнал ничего; чужая и просроченная cookie — тоже 401; параметр адреса не пропуск", async () => {
    expect((await zag(ID, null)).status).toBe(401);
    expect((await zag(ID, `${L.session.ADMIN_COOKIE}=1234567890123.${"0".repeat(64)}`)).status).toBe(401);
    const old = L.session.signAdminToken(Date.now() - 3 * 3600_000, process.env, "79001112233")!;
    expect((await zag(ID, `${L.session.ADMIN_COOKIE}=${old}`)).status).toBe(401);
    const viaUrl = await L.zag.GET(new Request(`https://x.test/api/admin/zagruzki/${ID}/tour?admin=1&o=${"k".repeat(40)}`), { params: Promise.resolve({ id: ID }) });
    expect(viaUrl.status).toBe(401);
    expect(await audit()).toHaveLength(0);
  });

  it("сотрудник: 302 на /try/<id>/tour и строка «admin.tour_open» с его маской; задания нет / не «Готово» — 404 без записи", async () => {
    const r = await zag(ID);
    expect(r.status).toBe(302);
    expect(r.headers.get("location")).toBe(`/try/${ID}/tour`);
    expect(await audit()).toMatchObject([{ action: "admin.tour_open", actor: "+7 900 ***-**-33" }]);
    await pg`update trial_jobs set status = 'failed' where id = ${ID}`;
    expect((await zag(ID)).status).toBe(404);
    expect((await zag(P + "net-takogo00000000")).status).toBe(404);
    expect(await audit()).toHaveLength(1);
  });

  it("тур неактивированной ссылки: покупателю — заглушка (403 «не активирована»), сотруднику — ворота пройдены; ссылка не активировалась и не гасла", async () => {
    const buyer = await tour(ID);
    expect(buyer.status).toBe(403);
    expect(await buyer.text()).toContain("не активирована");
    const staff = await tour(ID, cookie);
    expect(staff.status).not.toBe(403);                                              // ворота пройдены (тура-файлов в тесте нет — дальше «готовится», не «не активирована»)
    expect(staff.headers.get("set-cookie") ?? "").not.toContain("trial_tk");          // пропуск агента не выдан
    expect(await rebuilds()).toBe(0);                                                 // «Подтвердить планировку» не нажималось
    const again = await tour(ID);
    expect(again.status).toBe(403);                                                   // покупателю по-прежнему заглушка
    const [j] = await pg`select edit_key_hash is not null as keyed from trial_jobs where id = ${ID}`;
    expect(j!.keyed).toBe(true);
  });

  it("выход («Выйти») отзывает право: та же cookie после отзыва тур неактивированной ссылки больше не открывает", async () => {
    expect((await tour(ID, cookie)).status).not.toBe(403);
    await L.session.revokeAdminToken(cookie.split("=")[1], Date.now());
    expect((await tour(ID, cookie)).status).toBe(403);
  });

  it("список «Загрузок» (Z177-n81): у «Готово» — полный адрес тура с хостом сайта, без ключей, кук и параметров; у «ошибки» и «в работе» адреса нет", async () => {
    await pg`insert into trial_jobs (id, status, input_mime, input_bytes) values (${P + "fail0000000000000000"}, 'failed', 'image/png', 10)`;
    await pg`insert into trial_jobs (id, status, input_mime, input_bytes) values (${P + "run00000000000000000"}, 'running', 'image/png', 10)`;
    const uploads = await import("@/lib/admin/uploads");
    const view = await import("@/lib/admin/uploads-view");
    const r = await uploads.listUploads({ ...view.DEFAULT_QUERY, q: P } as never, { owner: false, origin: "https://192.168.0.44:8443" });
    const by = new Map(r.items.map((i) => [i.id, i]));
    expect(by.get(ID)!.tourUrl).toBe(`https://192.168.0.44:8443/try/${ID}/tour`);
    expect(by.get(ID)!.tourUrl).not.toMatch(/[?#]|k=|key|lk_admin|trial_tk/i);
    expect(by.get(P + "fail0000000000000000")!.tourUrl).toBeNull();
    expect(by.get(P + "run00000000000000000")!.tourUrl).toBeNull();
    const none = await uploads.listUploads({ ...view.DEFAULT_QUERY, q: P } as never, { owner: false });
    expect(none.items.every((i) => i.tourUrl === null)).toBe(true);                // адреса сайта не знаем — кнопки нет, а не неверный адрес
  });

  it("снятый / несуществующий тур — по-прежнему «больше не действует» (n40), сотруднику тоже", async () => {
    const r = await tour(P + "net-takogo00000000", cookie);
    expect([403, 404]).toContain(r.status);
    expect(await r.text()).not.toContain("не активирована");
  });
});
