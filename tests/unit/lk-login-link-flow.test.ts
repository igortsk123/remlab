import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z2846 (план Астры № 041, О3 «Вход»): вход по ссылке из бота — что получает человек, когда ссылка свежая, уже использована и устарела.
// Приёмка: «использованная и устаревшая ссылки дают предусмотренные результаты». На НАСТОЯЩЕЙ Postgres (пустая БД, схема из db/init/*.sql);
// гоняется только при TEST_DATABASE_URL. Ссылку выпускаем тем же путём, что бот (`issueTgCode` с `link: true`), Телеграм не нужен: отправитель записывает сообщение в память.
// Что держим (1 ссылка = 1 строка `lk_login_codes`, общая с кодом из бота):
//   1) свежая ссылка: 303 в кабинет (`/lk/limit`) + cookie кабинета, который читается обратно в номер сотрудника; строка погашена; «последний вход» отмечен;
//   2) использованная ссылка (повтор): 303 на «ссылка использована или устарела», БЕЗ cookie; строка не меняется;
//   3) устаревшая (срок вышел): тот же ответ, БЕЗ cookie, строка остаётся неиспользованной (чужую просрочку не «гасим»);
//   4) по ответу не видно причины: использованная, просроченная, выдуманная и ссылка выключенного сотрудника отвечают байт в байт одинаково;
//   5) код из той же записи гаснет вместе со ссылкой, а погашенный кодом сайта — гасит ссылку.
// Подробные случаи (вытеснение сверх трёх, закрытие по адресу, админ, страница GET) — в `lk-z177-n76-db.test.ts`; здесь — короткий договор «свежая / использованная / устаревшая».

const DB_URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const P = "lkfl-";
const PHONE_PREFIX = "7996";   // все телефоны теста — 7996XXXXXXX, чистим по нему
const STALE = "/lk/vhod/ustarela";

type Lib = {
  link: typeof import("@/app/api/lk/login/link/route");
  code: typeof import("@/lib/lk/login-code");
  session: typeof import("@/lib/lk/session");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;

// адреса по порядку, не случайно: у каждой попытки свой адрес, иначе счётчики частоты/неудач (они в базе) мешают повторам
let ipSeq = 0;
const ip = () => `198.77.${1 + Math.floor(ipSeq / 250) % 250}.${1 + (ipSeq++ % 250)}`;
let seq = 0;
const newPhone = (): string => `${PHONE_PREFIX}${String(Date.now() % 10_000).padStart(4, "0")}${String(seq++).padStart(3, "0")}`;
let chatSeq = 770_000;

/** Нажатие «Войти» на странице ссылки: форма шлёт токен POST-ом в адресе (?t=), как `components/lk/LinkEnter.tsx`. */
const followLink = (token: string, addr = ip()) =>
  L.link.POST(new Request(`https://x.test/api/lk/login/link?t=${encodeURIComponent(token)}`, { method: "POST", headers: { "content-type": "application/x-www-form-urlencoded", "x-forwarded-for": addr }, body: new URLSearchParams() }));
const pathOf = (r: Response): string => new URL(r.headers.get("location")!, "https://x.test").pathname;
const cookieOf = (r: Response): string | null => r.headers.get("set-cookie")?.split(";")[0] ?? null;
/** Что видит человек: статус, куда ведёт, выдали ли cookie — для сравнения «одинаково ли». */
const shape = (r: Response) => ({ status: r.status, to: r.headers.get("location"), cookie: r.headers.get("set-cookie") !== null });

async function partner(id: string, phone: string, o: { active?: boolean } = {}) {
  await pg`insert into partners (id, name, mode, phone, stopped) values (${id}, ${"Сайт " + id + " lkfl"}, 'live', ${phone}, false)`;
  await pg`insert into partner_staff (partner_id, phone, role, active) values (${id}, ${phone}, 'admin', ${o.active ?? true})`;
  return (await pg`select id::int as id from partner_staff where phone = ${phone}`)[0]!.id as number;
}

/** Выпустить код со ссылкой тем же путём, что бот; вернуть токен ссылки и код из сообщения. */
async function issue(phone: string): Promise<{ token: string; code: string }> {
  await L.code.bindTgContact(phone, ++chatSeq);
  const got: Array<{ token: string; code: string }> = [];
  const out = await L.code.issueTgCode(
    phone,
    async (_chat, text) => {
      const m = /^Код для входа: (\d{6}) ([A-Za-z0-9_-]{32})$/.exec(text);
      if (m) got.push({ code: m[1]!, token: m[2]! });
      return true;
    },
    ip(),
    (code, token) => `Код для входа: ${code} ${token ?? ""}`,
    undefined,
    { link: true, resendSec: 0 },
  );
  if (out !== "issued" || got.length !== 1) throw new Error("код не выпущен: " + out);
  return got[0]!;
}

describe.skipIf(!DB_URL)("Z2846: вход по ссылке из бота — свежая, использованная, устаревшая (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(DB_URL!);
    process.env.DATABASE_URL = DB_URL;
    process.env.TRIAL_OWN_KEY = OWN;
    process.env.PARTNER_API = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(DB_URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) {
        await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
      }
    });
    L = {
      link: await import("@/app/api/lk/login/link/route"),
      code: await import("@/lib/lk/login-code"),
      session: await import("@/lib/lk/session"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from rate_limits where key like 'lk-link:%'`;
    await pg`delete from lk_login_fails where who like 't:%' or who in (select 's:' || id from partner_staff where partner_id like ${P + "%"})`;
    await pg`delete from lk_login_codes where staff_id in (select id from partner_staff where partner_id like ${P + "%"})`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from admin_audit_log where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
    await pg`delete from lk_tg_contacts where phone like ${PHONE_PREFIX + "%"}`;
  };
  beforeEach(async () => {
    await clean();
  });
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("свежая ссылка: 303 в кабинет, cookie читается обратно в этого сотрудника, строка погашена, «последний вход» отмечен", async () => {
    const phone = newPhone();
    const sid = await partner(P + "a", phone);
    const { token } = await issue(phone);
    const r = await followLink(token);
    expect(r.status).toBe(303);
    expect(pathOf(r)).toBe("/lk/limit");
    const cookie = cookieOf(r);
    expect(cookie).toContain(L.session.LK_COOKIE + "=");
    expect(L.session.verifyLkToken(decodeURIComponent(cookie!.split("=").slice(1).join("=")), Date.now())).toBe(sid);
    const [row] = await pg`select used_at from lk_login_codes where staff_id = ${sid}`;
    expect(row!.used_at).not.toBeNull();
    const [st] = await pg`select last_login_at from partner_staff where id = ${sid}`;
    expect(st!.last_login_at).not.toBeNull();
  });

  it("использованная ссылка (повтор): 303 на страницу «использована или устарела», без cookie; строка не меняется", async () => {
    const phone = newPhone();
    const sid = await partner(P + "b", phone);
    const { token } = await issue(phone);
    expect(pathOf(await followLink(token))).toBe("/lk/limit");
    const [before] = await pg`select used_at from lk_login_codes where staff_id = ${sid}`;
    const again = await followLink(token);
    expect(again.status).toBe(303);
    expect(pathOf(again)).toBe(STALE);
    expect(again.headers.get("set-cookie")).toBeNull();
    const [after] = await pg`select used_at from lk_login_codes where staff_id = ${sid}`;
    expect(after!.used_at).toEqual(before!.used_at);   // повтор «время использования» не переписывает
  });

  it("устаревшая ссылка (срок вышел): 303 на ту же страницу, без cookie; строка остаётся неиспользованной", async () => {
    const phone = newPhone();
    const sid = await partner(P + "c", phone);
    const { token } = await issue(phone);
    await pg`update lk_login_codes set expires_at = now() - interval '1 second' where staff_id = ${sid}`;
    const r = await followLink(token);
    expect(r.status).toBe(303);
    expect(pathOf(r)).toBe(STALE);
    expect(r.headers.get("set-cookie")).toBeNull();
    const [row] = await pg`select used_at from lk_login_codes where staff_id = ${sid}`;
    expect(row!.used_at).toBeNull();
  });

  it("по ответу не видно причины: использованная, просроченная, выдуманная и ссылка выключенного сотрудника отвечают одинаково", async () => {
    const used = newPhone();
    const late = newPhone();
    const off = newPhone();
    await partner(P + "d1", used);
    const lateId = await partner(P + "d2", late);
    const offId = await partner(P + "d3", off);
    const u = await issue(used);
    const l = await issue(late);
    const o = await issue(off);
    await followLink(u.token);   // погасили
    await pg`update lk_login_codes set expires_at = now() - interval '1 second' where staff_id = ${lateId}`;
    await pg`update partner_staff set active = false where id = ${offId}`;
    const ghost = "A".repeat(32);   // годный по виду токен, которого нет в базе
    const seen = [await followLink(u.token), await followLink(l.token), await followLink(ghost), await followLink(o.token)].map(shape);
    expect(seen[0]).toEqual({ status: 303, to: STALE, cookie: false });
    for (const s of seen) expect(s).toEqual(seen[0]);
  });

  it("ссылка и код — одна запись: вошли по ссылке — код из того же сообщения не входит; код погашен на сайте — ссылка не входит", async () => {
    const p1 = newPhone();
    const p2 = newPhone();
    const s1 = await partner(P + "e1", p1);
    const s2 = await partner(P + "e2", p2);
    const a = await issue(p1);
    const b = await issue(p2);
    expect(pathOf(await followLink(a.token))).toBe("/lk/limit");
    const byCode = await L.code.verifyCode(p1, a.code, "tg", ip());
    expect(byCode).toEqual({ ok: false, reason: "bad" });   // код той же записи погас вместе со ссылкой
    const ok = await L.code.verifyCode(p2, b.code, "tg", ip());
    expect(ok).toEqual({ ok: true, staffId: s2 });
    const r = await followLink(b.token);
    expect(pathOf(r)).toBe(STALE);   // ввели код — погасла и ссылка
    expect(r.headers.get("set-cookie")).toBeNull();
    expect(s1).not.toBe(s2);
  });
});
