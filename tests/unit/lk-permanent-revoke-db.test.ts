import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z2847 (план Астры, задача 042): после отзыва постоянного кода ПРЕЖНИЙ вход недействителен — на НАСТОЯЩЕЙ Postgres, по настоящему пути входа.
// Не повтор `access-db.test.ts` (там cookie собирается вручную, отзыв проверяется на одном сотруднике): здесь сотрудник входит постоянным кодом через
// `/api/lk/login/verify`, получает cookie, видит себя в `/api/lk/session`; администратор компании отзывает код через `/api/lk/staff/[id]/code`;
// после этого ТА ЖЕ cookie — 401, старый код не пускает (ни как «постоянный», ни в поле «из Телеграма»), вход кодом из бота и новый постоянный код — работают.
// Границы: отзыв закрывает входы только этого сотрудника; чужая компания и сотрудник без права отозвать — отказ без последствий;
// повторный отзыв (кода уже нет) всё равно закрывает входы, открытые после первого. Отзыв владельцем («Админ») действует так же.
// Гоняется только при TEST_DATABASE_URL (пустая база), иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const P = "lkpr-";
const PHONE_PREFIX = "7998";   // телефоны теста — 7998XXXXXXX, чистим по нему

type Lib = {
  verify: typeof import("@/app/api/lk/login/verify/route");
  session: typeof import("@/app/api/lk/session/route");
  code: typeof import("@/app/api/lk/staff/[id]/code/route");
  st: typeof import("@/lib/access/staff");
  lk: typeof import("@/lib/lk/session");
  lc: typeof import("@/lib/lk/login-code");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;

// адреса по порядку, не случайные: счётчики частоты и ошибок входа считаются по паре «человек + адрес», совпадение давало бы ложный 429
let ipSeq = 0;
const ip = () => `198.18.${1 + Math.floor(ipSeq / 250) % 250}.${1 + (ipSeq++ % 250)}`;
let seq = 0;
const tick = (ms = 25) => new Promise<void>((r) => setTimeout(r, ms));

type Co = { id: string; adminId: number; adminCookie: string };
type Member = { id: number; phone: string };

const cookieOf = (r: Response): string | null => {
  const sc = r.headers.get("set-cookie");
  return sc ? sc.split(";")[0]! : null;
};
const tokenOf = (staffId: number) => `${L.lk.LK_COOKIE}=${L.lk.signLkToken(staffId, Date.now())!}`;
const whoami = async (cookie: string | null): Promise<number> =>
  (await L.session.GET(new Request("https://x.test/api/lk/session", { headers: cookie ? { cookie } : {} }))).status;
const enter = (phone: string, code: string, kind: "perm" | "tg") =>
  L.verify.POST(new Request("https://x.test/api/lk/login/verify", { method: "POST", headers: { "content-type": "application/json", "x-forwarded-for": ip() }, body: JSON.stringify({ phone, code, kind }) }));
/** Отзыв постоянного кода через ручку кабинета от имени cookie. */
const revokeVia = (cookie: string | null, staffId: number) =>
  L.code.POST(new Request(`https://x.test/api/lk/staff/${staffId}/code`, { method: "POST", headers: { "content-type": "application/json", "x-forwarded-for": ip(), ...(cookie ? { cookie } : {}) }, body: "{}" }), { params: Promise.resolve({ id: String(staffId) }) });

async function company(): Promise<Co> {
  const id = `${P}${Date.now().toString(36)}${++seq}`;
  await pg`insert into partners (id, name, mode) values (${id}, ${"Компания " + id}, 'test')`;
  const phone = `${PHONE_PREFIX}${String(1000000 + seq)}`.slice(0, 11);
  const [s] = await pg`insert into partner_staff (partner_id, phone, role, name) values (${id}, ${phone}, 'admin', 'Анна К.') returning id`;
  return { id, adminId: Number(s!.id), adminCookie: tokenOf(Number(s!.id)) };
}
async function member(partnerId: string, role: "accountant" | "admin" = "accountant"): Promise<Member> {
  const phone = `${PHONE_PREFIX}${String(2000000 + ++seq)}`.slice(0, 11);
  const [s] = await pg`insert into partner_staff (partner_id, phone, role, name) values (${partnerId}, ${phone}, ${role}, 'Пётр') returning id`;
  return { id: Number(s!.id), phone };
}
/** Выдать постоянный код сотруднику (как «Админ») и войти им — настоящим путём; вернуть код и cookie. */
async function loginWithPermanent(partnerId: string, m: Member): Promise<{ code: string; cookie: string }> {
  const code = await L.st.issuePermanentCodeFor(partnerId, m.id);
  expect(code).toMatch(/^\d{6}$/);
  const go = await enter(m.phone, code!, "perm");
  expect(go.status).toBe(200);
  const cookie = cookieOf(go)!;
  expect(cookie).toContain(L.lk.LK_COOKIE);
  expect(await whoami(cookie)).toBe(200);
  return { code: code!, cookie };
}

describe.skipIf(!URL)("постоянный код сотрудника: после отзыва прежний вход недействителен — Z2847 / задача 042 (real postgres)", () => {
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
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) {
        await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
      }
    });
    L = {
      verify: await import("@/app/api/lk/login/verify/route"),
      session: await import("@/app/api/lk/session/route"),
      code: await import("@/app/api/lk/staff/[id]/code/route"),
      st: await import("@/lib/access/staff"),
      lk: await import("@/lib/lk/session"),
      lc: await import("@/lib/lk/login-code"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from rate_limits where key like 'lk-verify:%' or key like 'lk-staff-code%'`;
    await pg`delete from lk_login_fails where who in (select 's:' || id from partner_staff where partner_id like ${P + "%"}) or who like 'p:%'`;
    await pg`delete from lk_login_codes where staff_id in (select id from partner_staff where partner_id like ${P + "%"})`;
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

  it("вошёл постоянным кодом → администратор отозвал → та же cookie 401, старый код не пускает ни как «постоянный», ни в поле «из Телеграма»; код в базе снят", async () => {
    const co = await company();
    const m = await member(co.id);
    const { code, cookie } = await loginWithPermanent(co.id, m);
    expect(await whoami(co.adminCookie)).toBe(200);

    await tick();
    const r = await revokeVia(co.adminCookie, m.id);
    expect([r.status, await r.json()]).toEqual([200, { ok: true, had: true }]);

    expect(await whoami(cookie)).toBe(401);                      // вход, открытый до отзыва, закрыт
    expect((await enter(m.phone, code, "perm")).status).toBe(401);
    expect((await enter(m.phone, code, "tg")).status).toBe(401);   // поле принимает любой годный код — этот уже негоден
    const [row] = await pg`select code_hash, code_set_at, sessions_after from partner_staff where id = ${m.id}`;
    expect([row!.code_hash, row!.code_set_at, row!.sessions_after !== null]).toEqual([null, null, true]);
    expect(await whoami(co.adminCookie)).toBe(200);              // администратор, который отзывал, не выброшен
  });

  it("после отзыва: вход кодом из бота остаётся; новый постоянный код пускает, его cookie жива; старая cookie остаётся закрытой", async () => {
    const co = await company();
    const m = await member(co.id);
    const first = await loginWithPermanent(co.id, m);
    await tick();
    expect((await revokeVia(co.adminCookie, m.id)).status).toBe(200);
    expect(await whoami(first.cookie)).toBe(401);
    await tick();

    // код из бота: подпись кода, 10 минут, один раз — как у `issueTgCode`; отзыв постоянного кода его не трогает
    const tg = "424242";
    await pg`insert into lk_login_codes (staff_id, code_hash, expires_at) values (${m.id}, ${L.lc.codeHash(m.id, tg)}, now() + interval '10 minutes')`;
    const viaBot = await enter(m.phone, tg, "tg");
    expect(viaBot.status).toBe(200);
    expect(await whoami(cookieOf(viaBot))).toBe(200);

    await tick();
    const fresh = await L.st.issuePermanentCodeFor(co.id, m.id);
    expect(fresh).toMatch(/^\d{6}$/);
    const again = await enter(m.phone, fresh!, "perm");
    expect(again.status).toBe(200);
    const newCookie = cookieOf(again)!;
    expect(await whoami(newCookie)).toBe(200);
    expect(await whoami(first.cookie)).toBe(401);                // выдача нового кода старый вход не воскрешает
    if (fresh !== first.code) expect((await enter(m.phone, first.code, "perm")).status).toBe(401);
  });

  it("повторный отзыв (кода уже нет, had: false) всё равно закрывает вход, открытый после первого отзыва", async () => {
    const co = await company();
    const m = await member(co.id);
    await loginWithPermanent(co.id, m);
    await tick();
    expect((await (await revokeVia(co.adminCookie, m.id)).json())).toEqual({ ok: true, had: true });
    await tick();
    const tg = "515151";
    await pg`insert into lk_login_codes (staff_id, code_hash, expires_at) values (${m.id}, ${L.lc.codeHash(m.id, tg)}, now() + interval '10 minutes')`;
    const opened = cookieOf(await enter(m.phone, tg, "tg"))!;
    expect(await whoami(opened)).toBe(200);
    await tick();
    expect((await (await revokeVia(co.adminCookie, m.id)).json())).toEqual({ ok: true, had: false });
    expect(await whoami(opened)).toBe(401);
  });

  it("границы: отзыв закрывает входы только этого сотрудника; чужая компания — 404 без последствий; сотрудник без права «Сотрудники» — 403 без последствий", async () => {
    const co = await company();
    const other = await company();
    const m = await member(co.id);
    const colleague = await member(co.id);
    const stranger = await member(other.id);
    const a = await loginWithPermanent(co.id, m);
    const b = await loginWithPermanent(co.id, colleague);
    const c = await loginWithPermanent(other.id, stranger);

    await tick();
    expect((await revokeVia(other.adminCookie, m.id)).status).toBe(404);   // администратор чужой компании
    expect((await revokeVia(a.cookie, m.id)).status).toBe(403);            // сам сотрудник без права управлять сотрудниками
    expect((await revokeVia(null, m.id)).status).toBe(401);                // без входа
    expect(await whoami(a.cookie)).toBe(200);
    expect((await enter(m.phone, a.code, "perm")).status).toBe(200);       // код цел
    const [intact] = await pg`select code_hash is not null as has, sessions_after from partner_staff where id = ${m.id}`;
    expect([intact!.has, intact!.sessions_after]).toEqual([true, null]);

    await tick();
    expect((await revokeVia(co.adminCookie, m.id)).status).toBe(200);
    expect(await whoami(a.cookie)).toBe(401);
    expect(await whoami(b.cookie)).toBe(200);                    // коллега той же компании не затронут
    expect(await whoami(c.cookie)).toBe(200);                    // чужая компания не затронута
    expect((await enter(colleague.phone, b.code, "perm")).status).toBe(200);
    expect((await enter(stranger.phone, c.code, "perm")).status).toBe(200);
  });

  it("отзыв владельцем («Админ») действует так же: вход закрыт, код снят, в журнале — «админ»; чужой сотрудник — not_found без изменений", async () => {
    const co = await company();
    const other = await company();
    const m = await member(co.id);
    const { code, cookie } = await loginWithPermanent(co.id, m);
    await tick();
    expect(await L.st.revokePermanentCode(other.id, m.id, "owner")).toEqual({ ok: false, error: "not_found" });   // не в той компании
    expect(await whoami(cookie)).toBe(200);
    expect(await L.st.revokePermanentCode(co.id, m.id, "owner")).toEqual({ ok: true, had: true });
    expect(await whoami(cookie)).toBe(401);
    expect((await enter(m.phone, code, "perm")).status).toBe(401);
    const ev = await pg`select actor from admin_audit_log where partner_id = ${co.id} and action = 'perm_code.revoked'`;
    expect(ev.map((e) => e.actor)).toEqual(["админ"]);
  });
});
