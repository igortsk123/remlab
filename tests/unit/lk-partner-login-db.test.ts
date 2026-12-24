import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Вход партнёра в кабинет по ссылке с почты на НАСТОЯЩЕЙ Postgres (T-20261223-lk-dizajn, кадр 1, решение ❓33):
// почта → письмо со ссылкой → кнопка → cookie → «кто вошёл». Ответ на запрос ссылки один для любой почты; ссылка одноразовая и на 15 минут;
// остановленный партнёр и выключенный сотрудник не входят и сразу вылетают; чужой Origin — 403; перебор — 429.
// Гоняется только при TEST_DATABASE_URL (CI — job с сервисом postgres), иначе пропускается.

const mails: { to: string; subject: string; text: string }[] = [];
vi.mock("@/lib/leads/mailer", () => ({
  sendLeadEmail: async (to: string, subject: string, text: string) => {
    mails.push({ to, subject, text });
    return true;
  },
}));

const URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const P = "lklg-";
const E = "lklg-test.example";   // все почты теста — на этом домене, чистим по нему

type Lib = {
  login: typeof import("@/app/api/lk/login/route");
  enter: typeof import("@/app/api/lk/enter/route");
  session: typeof import("@/app/api/lk/session/route");
  link: typeof import("@/lib/lk/login-link");
  lk: typeof import("@/lib/lk/session");
  admin: typeof import("@/lib/admin/session");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;

// у каждого запроса свой «адрес», иначе счётчики попыток (они в базе) мешают повторам
const ip = () => `198.51.100.${1 + Math.floor(Math.random() * 250)}`;
let seq = 0;
const mail = () => `u${Date.now().toString(36)}${seq++}@${E}`;
const ask = (email: unknown, extra: Record<string, string> = {}, addr = ip()) =>
  L.login.POST(new Request("https://x.test/api/lk/login", { method: "POST", headers: { "content-type": "application/json", "x-forwarded-for": addr, ...extra }, body: typeof email === "string" && email.startsWith("{") ? email : JSON.stringify({ email }) }));
const press = (t: string, extra: Record<string, string> = {}) => {
  const f = new FormData();
  f.set("t", t);
  return L.enter.POST(new Request("https://x.test/api/lk/enter", { method: "POST", headers: { "x-forwarded-for": ip(), ...extra }, body: f }));
};
const whoami = (cookie: string | null) => L.session.GET(new Request("https://x.test/api/lk/session", { headers: cookie ? { cookie } : {} }));
const cookieOf = (r: Response): string | null => {
  const sc = r.headers.get("set-cookie");
  return sc ? sc.split(";")[0]! : null;
};
/** Ссылка из последнего письма на эту почту. */
const tokenFor = (email: string): string => {
  const m = [...mails].reverse().find((x) => x.to === email);
  const t = m && /\/lk\/vhod\/ssylka\?t=([A-Za-z0-9_-]{43})/.exec(m.text)?.[1];
  if (!t) throw new Error("нет письма со ссылкой для " + email);
  return t;
};
/** Запросить и войти: возвращает cookie. */
async function enterAs(email: string): Promise<string> {
  await ask(email);
  await vi.waitFor(() => expect(mails.some((x) => x.to === email)).toBe(true));
  const r = await press(tokenFor(email));
  return cookieOf(r)!;
}

async function partner(id: string, name: string, email: string | null, o: { stopped?: boolean } = {}) {
  await pg`insert into partners (id, name, mode, email, stopped) values (${id}, ${name}, 'live', ${email}, ${o.stopped ?? false})`;
}

describe.skipIf(!URL)("кабинет партнёра: вход по ссылке с почты (real postgres)", () => {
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
      login: await import("@/app/api/lk/login/route"),
      enter: await import("@/app/api/lk/enter/route"),
      session: await import("@/app/api/lk/session/route"),
      link: await import("@/lib/lk/login-link"),
      lk: await import("@/lib/lk/session"),
      admin: await import("@/lib/admin/session"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from lk_login_links where staff_id in (select id from partner_staff where partner_id like ${P + "%"})`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
    mails.length = 0;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("почта партнёра из «Партнёры»: письмо со ссылкой, в базе только хеш, кнопка → cookie → партнёр виден; почты и ссылки в ответах нет", async () => {
    const email = mail();
    await partner(P + "a", "Сайт «Квартиры 24»", email);
    const r = await ask(`  ${email.toUpperCase()} `.trim());   // регистр не важен
    expect(r.status).toBe(200);
    expect(await r.json()).toEqual({ ok: true });
    await vi.waitFor(() => expect(mails).toHaveLength(1));
    expect(mails[0]!.to).toBe(email);
    expect(mails[0]!.subject).toBe("Вход в кабинет RemLab");
    expect(mails[0]!.text).toContain("15 минут");
    const t = tokenFor(email);
    expect(mails[0]!.text).toContain(`https://remont-lab.online/lk/vhod/ssylka?t=${t}`);   // чужой хост в запросе → адрес сайта (publicOrigin)

    const [row] = await pg`select token_hash, used_at, extract(epoch from expires_at - created_at)::float as ttl from lk_login_links`;
    expect(row!.token_hash).toBe(L.link.tokenHash(t));
    expect(JSON.stringify(row)).not.toContain(t);
    expect(row!.used_at).toBeNull();
    expect(Math.abs(Number(row!.ttl) - 900)).toBeLessThan(2);   // 15 минут
    const [staff] = await pg`select role, active from partner_staff where email = ${email}`;
    expect(staff).toMatchObject({ role: "admin", active: true });

    const go = await press(t);
    expect(go.status).toBe(303);
    expect(go.headers.get("location")).toBe("/lk/limit");
    const sc = go.headers.get("set-cookie")!;
    expect(sc).toMatch(/HttpOnly/);
    expect(sc).toMatch(/SameSite=Lax/);
    expect(sc).not.toContain(t);
    const me = await whoami(cookieOf(go));
    expect(me.status).toBe(200);
    const txt = await me.text();
    expect(JSON.parse(txt)).toEqual({ partner: { id: P + "a", name: "Сайт «Квартиры 24»" }, role: "admin" });
    expect(txt).not.toContain(email);
  });

  it("неизвестная и неправильная почта: тот же ответ 200 {ok:true}, письма и записей нет; не почта — 400", async () => {
    await partner(P + "a", "Есть", mail());
    for (const e of [mail(), "никто@" + E, "x@y.zz"]) {
      const r = await ask(e);
      expect(r.status).toBe(200);
      expect(await r.json()).toEqual({ ok: true });
    }
    await new Promise((r) => setTimeout(r, 100));
    expect(mails).toHaveLength(0);
    expect(Number((await pg`select count(*)::int as n from lk_login_links`)[0]!.n)).toBe(0);
    for (const bad of ["", "abc", "a@b", 42, null, "{не json", "x".repeat(300) + "@" + E]) expect((await ask(bad)).status).toBe(400);
  });

  it("ссылка одноразовая: второе нажатие — на вход с пометкой, без cookie", async () => {
    const email = mail();
    await partner(P + "a", "Один раз", email);
    await ask(email);
    await vi.waitFor(() => expect(mails).toHaveLength(1));
    const t = tokenFor(email);
    expect(await L.link.peekLoginLink(t)).toBe(true);   // страница ничего не гасит
    expect(await L.link.peekLoginLink(t)).toBe(true);
    expect(cookieOf(await press(t))).not.toBeNull();
    expect(await L.link.peekLoginLink(t)).toBe(false);
    const again = await press(t);
    expect(again.status).toBe(303);
    expect(again.headers.get("location")).toBe("/lk/vhod?e=link");
    expect(again.headers.get("set-cookie")).toBeNull();
  });

  it("два нажатия одновременно: войдёт одно", async () => {
    const email = mail();
    await partner(P + "a", "Гонка", email);
    await ask(email);
    await vi.waitFor(() => expect(mails).toHaveLength(1));
    const t = tokenFor(email);
    const res = await Promise.all([press(t), press(t), press(t)]);
    expect(res.filter((r) => r.headers.get("set-cookie")).length).toBe(1);
  });

  it("срок 15 минут: старая ссылка не входит; новый запрос гасит прежнюю ссылку", async () => {
    const email = mail();
    await partner(P + "a", "Срок", email);
    await ask(email);
    await vi.waitFor(() => expect(mails).toHaveLength(1));
    const old = tokenFor(email);
    await pg`update lk_login_links set expires_at = now() - interval '1 second'`;
    expect(await L.link.peekLoginLink(old)).toBe(false);
    expect((await press(old)).headers.get("location")).toBe("/lk/vhod?e=link");

    await ask(email);
    await vi.waitFor(() => expect(mails).toHaveLength(2));
    const first = tokenFor(email);
    await ask(email);
    await vi.waitFor(() => expect(mails).toHaveLength(3));
    const second = tokenFor(email);
    expect(second).not.toBe(first);
    expect((await press(first)).headers.get("location")).toBe("/lk/vhod?e=link");   // прежняя погашена новым запросом
    expect(cookieOf(await press(second))).not.toBeNull();
  });

  it("мусор вместо ссылки и чужая ссылка — на вход, без cookie", async () => {
    for (const t of ["", "x", "A".repeat(43), "A".repeat(44), "../../etc"]) {
      const r = await press(t);
      expect(r.headers.get("location")).toBe("/lk/vhod?e=link");
      expect(r.headers.get("set-cookie")).toBeNull();
    }
    const nofield = await L.enter.POST(new Request("https://x.test/api/lk/enter", { method: "POST", headers: { "x-forwarded-for": ip() }, body: new FormData() }));
    expect(nofield.headers.get("location")).toBe("/lk/vhod?e=link");
  });

  it("остановленный партнёр не получает ссылку; уже вошедшего кабинет закрывает сразу (по базе, не по сроку cookie)", async () => {
    const email = mail();
    await partner(P + "s", "Скоро остановят", email);
    const cookie = await enterAs(email);
    expect((await whoami(cookie)).status).toBe(200);
    await pg`update partners set stopped = true where id = ${P + "s"}`;
    expect((await whoami(cookie)).status).toBe(401);
    mails.length = 0;
    await ask(email);
    await new Promise((r) => setTimeout(r, 100));
    expect(mails).toHaveLength(0);
    await pg`update partners set stopped = false where id = ${P + "s"}`;
    expect((await whoami(cookie)).status).toBe(200);
    await pg`delete from lk_login_links`;
    await pg`delete from partner_staff where partner_id = ${P + "s"}`;
    await pg`delete from partners where id = ${P + "s"}`;
    expect((await whoami(cookie)).status).toBe(401);   // партнёр удалён
  });

  it("ссылка, выданная до остановки, после остановки не входит; выключенный сотрудник — тоже", async () => {
    const email = mail();
    await partner(P + "a", "Остановка", email);
    await ask(email);
    await vi.waitFor(() => expect(mails).toHaveLength(1));
    const t = tokenFor(email);
    await pg`update partners set stopped = true where id = ${P + "a"}`;
    const r = await press(t);
    expect(r.headers.get("set-cookie")).toBeNull();
    expect(r.headers.get("location")).toBe("/lk/vhod?e=link");

    await pg`update partners set stopped = false where id = ${P + "a"}`;
    await ask(email);
    await vi.waitFor(() => expect(mails).toHaveLength(2));
    const t2 = tokenFor(email);
    await pg`update partner_staff set active = false where email = ${email}`;
    expect((await press(t2)).headers.get("set-cookie")).toBeNull();
    mails.length = 0;
    await ask(email);
    await new Promise((r) => setTimeout(r, 100));
    expect(mails).toHaveLength(0);   // выключенному ссылку не шлём, и «внести заново» из почты партнёра не получается
  });

  it("каждый видит только своё: два партнёра, два сотрудника; подмена сотрудника в cookie, cookie без подписи и cookie владельца — 401", async () => {
    const ea = mail();
    const eb = mail();
    await partner(P + "a", "Первый", ea);
    await partner(P + "b", "Второй", eb);
    const ca = await enterAs(ea);
    const cb = await enterAs(eb);
    expect(((await (await whoami(ca)).json()) as { partner: { name: string } }).partner.name).toBe("Первый");
    expect(((await (await whoami(cb)).json()) as { partner: { name: string } }).partner.name).toBe("Второй");
    const [, rest] = ca.split("=") as [string, string];
    const [id, until, mac] = rest.split(".") as [string, string, string];
    expect((await whoami(`${L.lk.LK_COOKIE}=${Number(id) + 1}.${until}.${mac}`)).status).toBe(401);
    expect((await whoami(null)).status).toBe(401);
    expect((await whoami(`${L.lk.LK_COOKIE}=garbage`)).status).toBe(401);
    expect((await whoami(`${L.lk.LK_COOKIE}=${P}a.${until}.${mac}`)).status).toBe(401);   // старый вид cookie (по ключу) не годится
    expect((await whoami(`${L.admin.ADMIN_COOKIE}=${L.admin.signAdminToken(Date.now())!}`)).status).toBe(401);
  });

  it("одна почта — один кабинет: у двух партнёров та же почта — входит первый, второй не отбирает", async () => {
    const email = mail();
    await partner(P + "a", "Старший", email);
    await new Promise((r) => setTimeout(r, 20));
    await partner(P + "b", "Младший", email);
    const c = await enterAs(email);
    expect(((await (await whoami(c)).json()) as { partner: { id: string } }).partner.id).toBe(P + "a");
  });

  it("роль «бухгалтер» из partner_staff доходит до ответа; сотрудник со своей почтой входит без почты партнёра", async () => {
    await partner(P + "a", "С бухгалтером", null);
    const acc = mail();
    await pg`insert into partner_staff (partner_id, email, role) values (${P + "a"}, ${acc}, 'accountant')`;
    const c = await enterAs(acc);
    expect(await (await whoami(c)).json()).toEqual({ partner: { id: P + "a", name: "С бухгалтером" }, role: "accountant" });
  });

  it("чужой Origin — 403 и на запросе ссылки, и на кнопке; свой хост — можно", async () => {
    const email = mail();
    await partner(P + "o", "Origin", email);
    const r = await ask(email, { origin: "https://evil.example" });
    expect(r.status).toBe(403);
    await new Promise((x) => setTimeout(x, 50));
    expect(mails).toHaveLength(0);
    expect((await ask(email, { origin: "https://x.test" })).status).toBe(200);
    await vi.waitFor(() => expect(mails).toHaveLength(1));
    const t = tokenFor(email);
    const bad = await press(t, { origin: "https://evil.example" });
    expect(bad.status).toBe(403);
    expect(bad.headers.get("set-cookie")).toBeNull();
    expect(await L.link.peekLoginLink(t)).toBe(true);   // чужой запрос ссылку не сжёг
  });

  it("частота: с одного адреса 10 запросов за 10 минут, одиннадцатый — 429 с Retry-After; на одну почту — 5 за 15 минут", async () => {
    const addr = ip();
    for (let i = 0; i < 10; i++) expect((await ask(mail(), {}, addr)).status).toBe(200);
    const r = await ask(mail(), {}, addr);
    expect(r.status).toBe(429);
    expect(Number(r.headers.get("retry-after"))).toBeGreaterThan(0);

    const same = mail();
    for (let i = 0; i < 5; i++) expect((await ask(same)).status).toBe(200);
    const sixth = await ask(same);
    expect(sixth.status).toBe(429);
    expect((await ask(mail())).status).toBe(200);   // другая почта с другого адреса — не затронута
  });
});
