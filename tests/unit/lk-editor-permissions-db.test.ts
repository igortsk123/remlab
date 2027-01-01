import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// ПЛАН АСТРЫ №1025 (группа «Единый пакет и правки агента»): править задание может только уполномоченный сотрудник, а отзыв доступа действует и по СТАРОЙ ссылке правки.
// На НАСТОЯЩЕЙ Postgres, без подмены загрузки задания и сотрудника (`editorGate` с настоящими `loadEditJob`/`staffNow`), как его зовёт каждая ручка агента `/api/trial/<id>/…`.
// «Старая ссылка» = тот же адрес с ключом `?k=` и тот же вход (cookie), что работали до отзыва: запрос собирается один раз и повторяется после каждого отзыва.
// Отзыв: остановка сотрудника, смена роли, отзыв постоянного кода (настоящая ручка `/api/lk/staff/[id]/code`: открытые до него входы закрываются), остановка компании (правка нельзя, чтение можно).
// Гоняется только при TEST_DATABASE_URL (ПУСТАЯ база: тесты чистят таблицы), иначе пропускается. Номера и телефоны — только здесь.

const URL = process.env.TEST_DATABASE_URL;
const P = "edp-";
const KEY = "k".repeat(24);   // ключ правки в ссылке: сам по себе права не даёт, ворота его не проверяют (это делает ручка), нужен только как признак «обращение агента»

type Lib = {
  gate: typeof import("@/lib/trial/editor-gate");
  code: typeof import("@/app/api/lk/staff/[id]/code/route");
  lk: typeof import("@/lib/lk/session");
  jobs: typeof import("@/lib/access/jobs");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;
let initFiles: string[] = [];
const initDir = path.join(process.cwd(), "db/init");

const tokenOf = (staffId: number, at = Date.now()) => `${L.lk.LK_COOKIE}=${L.lk.signLkToken(staffId, at)!}`;
/** Подделка подписи: последний знак (hex) заменяется ДРУГИМ. Замена «всегда на 0» в 1 случае из 16 возвращала настоящую подпись — тест мигал (вердикт p4, Z4094). */
const forged = (t: string): string => t.replace(/.$/, (c) => (c === "0" ? "1" : "0"));
const ip = () => `192.0.2.${1 + Math.floor(Math.random() * 250)}`;

/** Запрос агента к ручке правки: ссылка с ключом + вход. Метод по умолчанию — правка (POST). */
const edit = (id: string, cookie: string | null, method = "POST") =>
  new Request(`https://x.test/api/trial/${P + id}/plan?k=${KEY}`, { method, headers: { ...(cookie ? { cookie } : {}), "x-forwarded-for": ip() } });
/** Ответ ворот: null — пустили; иначе статус и код отказа. */
const verdict = async (r: Response | null): Promise<string> => (r === null ? "ok" : `${r.status} ${((await r.json()) as { error?: string }).error}`);
const gate = async (id: string, cookie: string | null, method = "POST") => verdict(await L.gate.editorGate(edit(id, cookie, method), P + id));

async function company(): Promise<{ id: string; admin: number }> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode) values (${id}, ${"Партнёр " + id}, 'test')`;
  const [s] = await pg`insert into partner_staff (partner_id, phone, role, name) values (${id}, ${"7921" + String(1000000 + n)}, 'admin', 'Анна К.') returning id`;
  return { id, admin: Number(s!.id) };
}
async function staff(partnerId: string, role: "agent" | "accountant"): Promise<number> {
  const [s] = await pg`insert into partner_staff (partner_id, phone, role, name, can_try, can_api)
    values (${partnerId}, ${"7922" + String(1000000 + ++n)}, ${role}, ${role === "agent" ? "Пётр" : "Ирина"}, ${role === "agent"}, false) returning id`;
  return Number(s!.id);
}
/** Редактируемое задание партнёра (канал lk, не старое); by = автор-сотрудник, null — ключ компании. */
async function job(id: string, partnerId: string, by: number | null, channel = "lk") {
  await pg`insert into trial_jobs (id, status, partner_id, edit_key_hash, input_mime, input_bytes, created_by_staff_id, source_channel)
    values (${P + id}, 'done', ${partnerId}, ${"h".repeat(64)}, 'image/png', 10, ${by}, ${channel})`;
}

describe.skipIf(!URL)("кто правит задание и отзыв доступа по старой ссылке — №1025 (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = "o".repeat(40);
    process.env.PARTNER_API = "1";
    process.env.TRY_LOGIN = "1";   // без него ворота правки выключены и пускают всех (`tryLoginOn`)
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    initFiles = (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort();
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of initFiles) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      gate: await import("@/lib/trial/editor-gate"),
      code: await import("@/app/api/lk/staff/[id]/code/route"),
      lk: await import("@/lib/lk/session"),
      jobs: await import("@/lib/access/jobs"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from trial_jobs where id like ${P + "%"}`;
    await pg`delete from admin_audit_log where partner_id like ${P + "%"}`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("правят: автор-агент своё, администратор любое задание своей компании", async () => {
    const p = await company();
    const a = await staff(p.id, "agent"), b = await staff(p.id, "agent");
    await job("mine", p.id, a);
    await job("his", p.id, b);
    await job("key", p.id, null);
    expect(await gate("mine", tokenOf(a))).toBe("ok");
    expect(await gate("mine", tokenOf(a), "GET")).toBe("ok");
    for (const j of ["mine", "his", "key"]) expect(await gate(j, tokenOf(p.admin))).toBe("ok");
  });

  it("не правят: чужой агент, агент на задание ключа компании, бухгалтер — 403; чужая компания — 404; без входа и с просроченным входом — 401", async () => {
    const p = await company(), q = await company();
    const a = await staff(p.id, "agent"), b = await staff(p.id, "agent"), acc = await staff(p.id, "accountant");
    await job("mine", p.id, a);
    await job("key", p.id, null);
    expect(await gate("mine", tokenOf(b))).toBe("403 forbidden");
    expect(await gate("key", tokenOf(a))).toBe("403 forbidden");
    expect(await gate("mine", tokenOf(acc))).toBe("403 forbidden");
    expect(await gate("mine", tokenOf(q.admin))).toBe("404 not_found");
    expect(await gate("mine", null)).toBe("401 login_required");
    expect(await gate("mine", tokenOf(a, Date.now() - 13 * 60 * 60 * 1000))).toBe("401 login_required");   // вход старше 12 часов
    // подделка подписи — на настоящих входах, ищем нарочно и с последним знаком «0» (на нём прежняя замена «на 0» не меняла подпись), и с другим
    const nul: string[] = [], drugoj: string[] = [];
    for (let at = Date.now(), i = 0; (nul.length < 2 || drugoj.length < 2) && i < 5000; i++, at--) {
      const t = L.lk.signLkToken(a, at)!;
      (t.endsWith("0") ? nul : drugoj).push(t);
    }
    expect(nul.length).toBeGreaterThanOrEqual(2);
    for (const t of [...nul.slice(0, 2), ...drugoj.slice(0, 2)]) {
      expect(await gate("mine", `${L.lk.LK_COOKIE}=${t}`)).toBe("ok");                       // сами по себе настоящие
      expect(await gate("mine", `${L.lk.LK_COOKIE}=${forged(t)}`)).toBe("401 login_required");   // подделка подписи
    }
  });

  it("TRY_LOGIN выключен — ворота пустые, /try как раньше: чужой агент, без входа и подделка проходят; включили — отказы вернулись", async () => {
    const p = await company();
    const a = await staff(p.id, "agent"), b = await staff(p.id, "agent");
    await job("mine", p.id, a);
    expect(await gate("mine", tokenOf(b))).toBe("403 forbidden");
    delete process.env.TRY_LOGIN;
    try {
      expect(await gate("mine", tokenOf(b))).toBe("ok");
      expect(await gate("mine", null)).toBe("ok");
      expect(await gate("mine", `${L.lk.LK_COOKIE}=${forged(L.lk.signLkToken(a, Date.now())!)}`)).toBe("ok");
    } finally {
      process.env.TRY_LOGIN = "1";
    }
    expect(await gate("mine", tokenOf(b))).toBe("403 forbidden");
    expect(await gate("mine", null)).toBe("401 login_required");
  });

  it("закрытые каналы (api) и обычное задание /try воротами не решаются — как раньше, без запроса прав", async () => {
    const p = await company();
    const b = await staff(p.id, "agent");
    await job("api", p.id, null, "api");
    await pg`insert into trial_jobs (id, status, edit_key_hash, input_mime, input_bytes) values (${P + "pub"}, 'done', ${"h".repeat(64)}, 'image/png', 10)`;
    expect(await gate("api", tokenOf(b))).toBe("ok");
    expect(await gate("pub", null)).toBe("ok");
  });

  it("отзыв: остановили сотрудника — та же ссылка и тот же вход закрыты сразу, вернули — снова открыты (ничего не кэшируется)", async () => {
    const p = await company();
    const a = await staff(p.id, "agent");
    await job("mine", p.id, a);
    const cookie = tokenOf(a);
    expect(await gate("mine", cookie)).toBe("ok");
    await pg`update partner_staff set active = false where id = ${a}`;
    expect(await gate("mine", cookie)).toBe("403 forbidden");
    expect(await gate("mine", cookie, "GET")).toBe("403 forbidden");   // ни правки, ни чтения
    await pg`update partner_staff set active = true where id = ${a}`;
    expect(await gate("mine", cookie)).toBe("ok");
  });

  it("отзыв: роль сменили на бухгалтера — право править по старой ссылке ушло; удалили сотрудника — 401", async () => {
    const p = await company();
    const a = await staff(p.id, "agent");
    await job("mine", p.id, a);
    const cookie = tokenOf(a);
    expect(await gate("mine", cookie)).toBe("ok");
    await pg`update partner_staff set role = 'accountant', can_try = false where id = ${a}`;
    expect(await gate("mine", cookie)).toBe("403 forbidden");
    await pg`update trial_jobs set created_by_staff_id = null where id = ${P + "mine"}`;   // как при удалении сотрудника: автор пуст
    await pg`delete from partner_staff where id = ${a}`;
    expect(await gate("mine", cookie)).toBe("401 login_required");
  });

  it("отзыв постоянного кода закрывает вход, открытый ДО отзыва: по старой ссылке правка закрыта; новый вход — открыт", async () => {
    const p = await company();
    const a = await staff(p.id, "agent");
    await job("mine", p.id, a);
    const before = tokenOf(a, Date.now() - 5_000);
    expect(await gate("mine", before)).toBe("ok");
    const r = await L.code.POST(new Request(`https://x.test/api/lk/staff/${a}/code`, { method: "POST", headers: { cookie: tokenOf(p.admin), "content-type": "application/json", "x-forwarded-for": ip() }, body: "{}" }),
      { params: Promise.resolve({ id: String(a) }) });
    expect(r.status).toBe(200);
    expect(await gate("mine", before)).toBe("401 login_required");
    expect(await gate("mine", before, "GET")).toBe("401 login_required");
    expect(await gate("mine", tokenOf(a, Date.now() + 3_000))).toBe("ok");   // новый вход по боту — работает (вход «из будущего» на 3 с — после отметки отзыва в базе)
    expect(await gate("mine", tokenOf(p.admin, Date.now() - 5_000))).toBe("ok");   // у администратора входы не тронуты
  });

  it("остановленная компания: ссылка открывает чтение (GET и HEAD), правка любым другим методом — 403 company_stopped; сняли остановку — правка снова", async () => {
    const p = await company();
    const a = await staff(p.id, "agent");
    await job("mine", p.id, a);
    const cookie = tokenOf(a);
    await pg`update partners set stopped = true where id = ${p.id}`;
    expect(await gate("mine", cookie, "GET")).toBe("ok");
    expect(await gate("mine", cookie, "HEAD")).toBe("ok");   // HEAD — тоже чтение (круг 3, поломка E4: убрали HEAD из условия остановки — остановленной компании отдавало бы 403)
    for (const m of ["POST", "PUT", "PATCH", "DELETE"]) expect(await gate("mine", cookie, m)).toBe("403 company_stopped");
    await pg`update partners set stopped = false where id = ${p.id}`;
    expect(await gate("mine", cookie)).toBe("ok");
  });

  it("HEAD: у остановленной компании это чтение (проходит), а POST и PATCH закрыты; у остановленного сотрудника закрыт и HEAD", async () => {
    const p = await company();
    const a = await staff(p.id, "agent");
    await job("mine", p.id, a);
    const cookie = tokenOf(a);
    await pg`update partners set stopped = true where id = ${p.id}`;
    expect(await gate("mine", cookie, "HEAD")).toBe("ok");
    expect(await gate("mine", cookie, "POST")).toBe("403 company_stopped");
    expect(await gate("mine", cookie, "PATCH")).toBe("403 company_stopped");
    await pg`update partners set stopped = false where id = ${p.id}`;
    await pg`update partner_staff set active = false where id = ${a}`;
    expect(await gate("mine", cookie, "HEAD")).toBe("403 forbidden");   // сотрудник остановлен — ни чтения, ни правок
  });

  it("правка по ссылке без входа (`linkEditAllowed`): флаг автора снят / остановлен — закрыто сразу, вернули — открыто; то же решение каждый раз", async () => {
    const p = await company();
    const a = await staff(p.id, "agent");
    await job("mine", p.id, a);
    expect(await L.jobs.linkEditAllowed(P + "mine")).toEqual({ ok: true });
    await pg`update partner_staff set role = 'accountant' where id = ${a}`;
    expect(await L.jobs.linkEditAllowed(P + "mine")).toEqual({ ok: false, reason: "author_off" });
    await pg`update partner_staff set role = 'agent' where id = ${a}`;
    expect(await L.jobs.linkEditAllowed(P + "mine")).toEqual({ ok: true });
    await pg`update partner_staff set active = false where id = ${a}`;
    expect(await L.jobs.linkEditAllowed(P + "mine")).toEqual({ ok: false, reason: "author_off" });
    await pg`update partner_staff set active = true where id = ${a}`;
    await pg`update partners set stopped = true where id = ${p.id}`;
    expect(await L.jobs.linkEditAllowed(P + "mine")).toEqual({ ok: false, reason: "company_stopped" });
  });
});
