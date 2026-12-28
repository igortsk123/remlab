import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// «Компания» партнёра (Z139) на НАСТОЯЩЕЙ Postgres: реквизиты (сохранение, журнал, ошибки полей), сотрудники (добавить по телефону с ролью, один номер — одна компания,
// остановить/вернуть, смена роли), правила «себя и последнего администратора остановить нельзя», бухгалтеру раздела нет, чужой Origin — 403, сессия остановленного закрывается сразу.
// Гоняется только при TEST_DATABASE_URL, иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const P = "lkcm-";
const ORG = { name: "ООО «Ромашка»", inn: "7707083893", kpp: "770701001", ogrn: "1027700132195", address: "117997, г. Москва, ул. Вавилова, д. 19" };

type Lib = {
  company: typeof import("@/app/api/lk/company/route");
  staff: typeof import("@/app/api/lk/staff/route");
  one: typeof import("@/app/api/lk/staff/[id]/route");
  lk: typeof import("@/lib/lk/session");
  auth: typeof import("@/lib/lk/auth");
  co: typeof import("@/lib/lk/company");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;

const ip = () => `192.0.2.${1 + Math.floor(Math.random() * 250)}`;
const hdr = (cookie: string | null, extra: Record<string, string> = {}) => ({ "content-type": "application/json", "x-forwarded-for": ip(), ...(cookie ? { cookie } : {}), ...extra });
const getCo = (cookie: string | null) => L.company.GET(new Request("https://x.test/api/lk/company", { headers: cookie ? { cookie } : {} }));
const putCo = (cookie: string | null, body: unknown, extra: Record<string, string> = {}) => L.company.POST(new Request("https://x.test/api/lk/company", { method: "POST", headers: hdr(cookie, extra), body: JSON.stringify(body) }));
const addSt = (cookie: string | null, body: unknown, extra: Record<string, string> = {}) => L.staff.POST(new Request("https://x.test/api/lk/staff", { method: "POST", headers: hdr(cookie, extra), body: JSON.stringify(body) }));
const chSt = (cookie: string | null, id: number, body: unknown) =>
  L.one.POST(new Request(`https://x.test/api/lk/staff/${id}`, { method: "POST", headers: hdr(cookie), body: JSON.stringify(body) }), { params: Promise.resolve({ id: String(id) }) });
const tokenOf = (staffId: number) => `${L.lk.LK_COOKIE}=${L.lk.signLkToken(staffId, Date.now())!}`;

async function make(): Promise<{ id: string; adminId: number; cookie: string }> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode) values (${id}, ${"Партнёр " + id}, 'test')`;
  const [s] = await pg`insert into partner_staff (partner_id, phone, role, name) values (${id}, ${"7900" + String(1000000 + n)}, 'admin', 'Анна К.') returning id`;
  return { id, adminId: Number(s!.id), cookie: tokenOf(Number(s!.id)) };
}
const staffOf = async (id: string) => (await pg`select id, phone, name, role, active from partner_staff where partner_id = ${id} order by id`) as unknown as Array<{ id: string; phone: string; name: string | null; role: string; active: boolean }>;

describe.skipIf(!URL)("кабинет партнёра: «Компания» — реквизиты и сотрудники (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = "o".repeat(40);
    process.env.PARTNER_API = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      company: await import("@/app/api/lk/company/route"),
      staff: await import("@/app/api/lk/staff/route"),
      one: await import("@/app/api/lk/staff/[id]/route"),
      lk: await import("@/lib/lk/session"),
      auth: await import("@/lib/lk/auth"),
      co: await import("@/lib/lk/company"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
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

  it("без входа — 401; чужой Origin — 403 и ничего не меняется", async () => {
    const a = await make();
    expect((await getCo(null)).status).toBe(401);
    expect((await putCo(null, ORG)).status).toBe(401);
    expect((await addSt(null, { phone: "+7 900 111-22-33", role: "admin" })).status).toBe(401);
    expect((await putCo(a.cookie, ORG, { origin: "https://evil.example" })).status).toBe(403);
    expect((await addSt(a.cookie, { phone: "+7 900 111-22-33", role: "admin" }, { origin: "https://evil.example" })).status).toBe(403);
    expect((await pg`select legal_name from partners where id = ${a.id}`)[0]!.legal_name).toBeNull();
    expect(await staffOf(a.id)).toHaveLength(1);
  });

  it("реквизиты: сохраняются, ответ — компания, чего не хватает и сотрудники; в журнал «было → стало»; те же значения — без новой записи", async () => {
    const a = await make();
    const first = await (await getCo(a.cookie)).json();
    expect(first).toMatchObject({ code: a.id, company: { name: "", inn: "", kpp: "", ogrn: "", address: "" }, missing: ["название", "ИНН", "ОГРН", "юридический адрес"], meId: a.adminId });
    const r = await putCo(a.cookie, ORG);
    expect(r.status).toBe(200);
    expect(await r.json()).toMatchObject({ company: ORG, missing: [] });
    expect(await pg`select legal_name, inn, kpp, ogrn, address from partners where id = ${a.id}`).toMatchObject([{ legal_name: ORG.name, inn: ORG.inn, kpp: ORG.kpp, ogrn: ORG.ogrn, address: ORG.address }]);
    expect((await putCo(a.cookie, ORG)).status).toBe(200);
    const log = await pg`select detail from admin_audit_log where partner_id = ${a.id} and action = 'lk.company'`;
    expect(log).toHaveLength(1);
    expect(log[0]!.detail).toMatchObject({ before: { name: "", inn: "" }, after: { name: ORG.name, inn: ORG.inn } });
    await putCo(a.cookie, { ...ORG, kpp: "", ogrn: "", address: "" });                                       // очистка — null, не пустая строка
    expect(await pg`select kpp, ogrn, address from partners where id = ${a.id}`).toEqual([{ kpp: null, ogrn: null, address: null }]);
  });

  it("плохие поля — 400 с кодом поля и ничего не меняется", async () => {
    const a = await make();
    await putCo(a.cookie, ORG);
    const cases: Array<[Record<string, string>, string]> = [
      [{ name: "" }, "bad_name"], [{ inn: "7707083894" }, "bad_inn"], [{ kpp: "123" }, "bad_kpp"], [{ ogrn: "1027700132196" }, "bad_ogrn"], [{ address: "ул" }, "bad_address"],
    ];
    for (const [bad, code] of cases) {
      const r = await putCo(a.cookie, { ...ORG, ...bad });
      expect([r.status, ((await r.json()) as { error: string }).error]).toEqual([400, code]);
    }
    expect(await pg`select legal_name, inn, ogrn from partners where id = ${a.id}`).toMatchObject([{ legal_name: ORG.name, inn: ORG.inn, ogrn: ORG.ogrn }]);
  });

  it("бухгалтеру раздела нет: GET/POST/добавить/изменить — 403 forbidden_role", async () => {
    const a = await make();
    const [acc] = await pg`insert into partner_staff (partner_id, phone, role) values (${a.id}, '79001239999', 'accountant') returning id`;
    const c = tokenOf(Number(acc!.id));
    expect((await getCo(c)).status).toBe(403);
    expect((await putCo(c, ORG)).status).toBe(403);
    expect((await addSt(c, { phone: "+7 900 111-22-33", role: "admin" })).status).toBe(403);
    expect((await chSt(c, a.adminId, { active: false })).status).toBe(403);
    expect((await staffOf(a.id)).find((s) => Number(s.id) === a.adminId)!.active).toBe(true);
  });

  it("добавить сотрудника: телефон «как пишут», имя, роль; список; плохой телефон/роль/имя — 400; номер уже у этой или другой компании — 409 phone_taken", async () => {
    const a = await make();
    const b = await make();
    const r = await addSt(a.cookie, { phone: "8 (913) 000-00-02", name: " Игорь  П. ", role: "accountant" });
    expect(r.status).toBe(201);
    const j = (await r.json()) as { staff: Array<{ name: string | null; phone: string; role: string; active: boolean }> };
    expect(j.staff.map((s) => [s.name, s.role, s.active])).toEqual([["Анна К.", "admin", true], ["Игорь П.", "accountant", true]]);
    expect(j.staff[1]!.phone).toBe("+7 913 000-00-02");
    expect((await staffOf(a.id)).map((s) => s.phone)).toContain("79130000002");
    for (const [body, code] of [[{ phone: "123", role: "admin" }, "bad_phone"], [{ phone: "+7 900 111-22-33", role: "boss" }, "bad_role"], [{ phone: "+7 900 111-22-33", role: "admin", name: "а".repeat(61) }, "bad_name"]] as const) {
      const x = await addSt(a.cookie, body);
      expect([x.status, ((await x.json()) as { error: string }).error]).toEqual([400, code]);
    }
    const same = await addSt(a.cookie, { phone: "+7 913 000-00-02", role: "admin" });                       // уже у этой компании
    expect([same.status, ((await same.json()) as { error: string }).error]).toEqual([409, "phone_taken"]);
    const other = await addSt(b.cookie, { phone: "+7 913 000-00-02", role: "admin" });                      // уже у другой компании
    expect([other.status, ((await other.json()) as { error: string }).error]).toEqual([409, "phone_taken"]);
    await pg`update partners set phone = '79135550000' where id = ${a.id}`;                                  // телефон, внесённый владельцем в «Партнёры», тоже занят
    expect(((await (await addSt(b.cookie, { phone: "+7 913 555-00-00", role: "admin" })).json()) as { error: string }).error).toBe("phone_taken");
    expect(await staffOf(b.id)).toHaveLength(1);
  });

  it("не больше 20 человек в компании (с остановленными)", async () => {
    const a = await make();
    for (let i = 0; i < 19; i++) expect((await addSt(a.cookie, { phone: `+7 913 100-00-${String(i).padStart(2, "0")}`, role: "accountant" })).status).toBe(201);
    const r = await addSt(a.cookie, { phone: "+7 913 200-00-00", role: "accountant" });
    expect([r.status, ((await r.json()) as { error: string }).error]).toEqual([409, "too_many"]);
  });

  it("остановить и вернуть: остановленный не входит сразу (сессия закрывается), его строка остаётся; смена роли; чужого сотрудника нет — 404", async () => {
    const a = await make();
    const b = await make();
    await addSt(a.cookie, { phone: "+7 913 000-00-02", name: "Игорь", role: "accountant" });
    const igor = (await staffOf(a.id)).find((s) => s.phone === "79130000002")!;
    const igorCookie = tokenOf(Number(igor.id));
    expect((await getCo(igorCookie)).status).toBe(403);                                                      // вошёл, но бухгалтер: «вошёл» отличим от 401
    expect((await chSt(a.cookie, Number(igor.id), { role: "admin" })).status).toBe(200);
    expect((await getCo(igorCookie)).status).toBe(200);                                                      // теперь администратор
    expect((await chSt(a.cookie, Number(igor.id), { active: false })).status).toBe(200);
    expect((await getCo(igorCookie)).status).toBe(401);                                                      // остановлен — вход закрыт сразу
    expect((await staffOf(a.id)).find((s) => s.phone === "79130000002")).toMatchObject({ active: false, name: "Игорь" });
    expect((await chSt(a.cookie, Number(igor.id), { active: true })).status).toBe(200);
    expect((await getCo(igorCookie)).status).toBe(200);
    const foreign = await chSt(b.cookie, Number(igor.id), { active: false });                                 // сотрудник другой компании
    expect(foreign.status).toBe(404);
    expect((await staffOf(a.id)).find((s) => s.phone === "79130000002")!.active).toBe(true);
    const log = await pg`select count(*)::int as n from admin_audit_log where partner_id = ${a.id} and action = 'lk.staff.change'`;
    expect(log[0]!.n).toBe(3);                                                                // роль, остановка, возврат — каждое в журнале; отказ чужому — нет
  });

  it("себя остановить нельзя (409 self); последнего администратора остановить или понизить нельзя (409 last_admin); есть второй — можно; пустое изменение — 400", async () => {
    const a = await make();
    const stop = await chSt(a.cookie, a.adminId, { active: false });
    expect([stop.status, ((await stop.json()) as { error: string }).error]).toEqual([409, "self"]);
    const down = await chSt(a.cookie, a.adminId, { role: "accountant" });                                    // единственный администратор — в бухгалтеры нельзя
    expect([down.status, ((await down.json()) as { error: string }).error]).toEqual([409, "last_admin"]);
    await addSt(a.cookie, { phone: "+7 913 000-00-03", role: "admin" });
    const second = (await staffOf(a.id)).find((s) => s.phone === "79130000003")!;
    expect((await chSt(a.cookie, a.adminId, { role: "accountant" })).status).toBe(200);                      // второй администратор есть — понизить себя можно
    const secondCookie = tokenOf(Number(second.id));
    const last = await chSt(secondCookie, a.adminId, { active: false });                                     // а вот остановить того, кто уже бухгалтер — можно
    expect(last.status).toBe(200);
    const self2 = await chSt(secondCookie, Number(second.id), { role: "accountant" });                       // он теперь единственный администратор
    expect([self2.status, ((await self2.json()) as { error: string }).error]).toEqual([409, "last_admin"]);
    expect((await chSt(secondCookie, Number(second.id), {})).status).toBe(400);
    expect((await chSt(secondCookie, Number(second.id), { active: "no" })).status).toBe(400);
    expect((await chSt(secondCookie, Number(second.id), { role: "boss" })).status).toBe(400);
    expect((await staffOf(a.id)).filter((s) => s.active && s.role === "admin")).toHaveLength(1);
  });

  it("остановленный партнёр (Р2): «Компания» читается, сотрудника не добавить — 403 company_stopped", async () => {
    const a = await make();
    await pg`update partners set stopped = true where id = ${a.id}`;
    expect((await getCo(a.cookie)).status).toBe(200);   // Р2 (28.12): остановленная компания — чтение 200, изменение 403 company_stopped
    const r = await addSt(a.cookie, { phone: "+7 913 000-00-09", role: "admin" });   // Р2 (сборка c2, 28.12): изменение остановленной компании — 403 company_stopped
    expect([r.status, ((await r.json()) as { error?: string }).error]).toEqual([403, "company_stopped"]);
  });

  it("«последний вход»: отметка времени пишется при входе и видна в списке", async () => {
    const a = await make();
    expect(((await (await getCo(a.cookie)).json()) as { staff: Array<{ lastLogin: string | null }> }).staff[0]!.lastLogin).toBeNull();
    await L.co.markLogin(a.adminId);
    expect(((await (await getCo(a.cookie)).json()) as { staff: Array<{ lastLogin: string | null }> }).staff[0]!.lastLogin).toMatch(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/);
  });
});
