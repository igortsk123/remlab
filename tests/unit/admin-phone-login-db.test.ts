import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Вход в «Админ» по телефону на НАСТОЯЩЕЙ Postgres (Z144, владелец TG 5762: «как в sup2, по номеру телефона, никаких ключей»):
// телефон из `ADMIN_PHONES` → код в Телеграм-бот (10 минут, один раз) или постоянный код из `ADMIN_CODES` → cookie «Админ». Ключа владельца в форме нет.
// По ответам нельзя узнать, настоящий ли телефон; пять неверных подряд закрывают вход паре «человек + адрес» на 15 минут, 50 за сутки — человеку на час (и настоящему, и чужому телефону одинаково);
// счёт и закрытие — общее ядро с кабинетом партнёра (`lib/login/engine.ts`), метки счётчиков свои (`a:`/`q:`). Телеграм подменён. Гоняется только при TEST_DATABASE_URL.

const URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const PHONE_PREFIX = "7998";

type Lib = {
  enter: typeof import("@/app/admin/enter/route");
  adm: typeof import("@/lib/admin/session");
  login: typeof import("@/lib/admin/login");
  engine: typeof import("@/lib/login/engine");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;

type Sent = { chat_id: number; text: string };
const sent: Sent[] = [];
const realFetch = globalThis.fetch;

let ipSeq = 0;
const ip = () => `198.52.${1 + Math.floor(ipSeq / 250) % 250}.${1 + (ipSeq++ % 250)}`;
let seq = 0;
const newPhone = (): string => `${PHONE_PREFIX}${String(Date.now() % 10_000).padStart(4, "0")}${String(seq++).padStart(3, "0")}`;
const pretty = (p: string) => `+${p[0]} ${p.slice(1, 4)} ${p.slice(4, 7)}-${p.slice(7, 9)}-${p.slice(9)}`;
const post = (body: unknown, extra: Record<string, string> = {}, addr = ip()) =>
  L.enter.POST(new Request("https://x.test/admin/enter", { method: "POST", headers: { "content-type": "application/json", "x-forwarded-for": addr, ...extra }, body: JSON.stringify(body) }));
const ask = (phone: unknown, addr = ip()) => post({ action: "request", phone }, {}, addr);
const enter = (phone: unknown, code: unknown, kind: string, addr = ip()) => post({ action: "verify", phone, code, kind }, {}, addr);
const cookieOf = (r: Response): string | null => {
  const sc = r.headers.get("set-cookie");
  return sc ? sc.split(";")[0]!.split("=").slice(1).join("=") : null;
};
const codeSentTo = (chat: number): string => {
  const m = [...sent].reverse().find((x) => x.chat_id === chat && /од для входа в «Админ»/.test(x.text));
  const c = m && /<code>(\d{6})<\/code>/.exec(m.text)?.[1];
  if (!c) throw new Error("нет кода для чата " + chat);
  return c;
};
let chatSeq = 800_000;
const newChat = () => ++chatSeq;
const connect = (phone: string, chat: number) => pg`insert into lk_tg_contacts (phone, chat_id) values (${phone}, ${chat}) on conflict (phone, chat_id) do update set created_at = now()`;
const admins = (phones: string[], codes: Record<string, string> = {}) => {
  process.env.ADMIN_PHONES = phones.join(",");
  process.env.ADMIN_CODES = Object.entries(codes).map(([p, c]) => `${p}:${c}`).join(",");
};
const bot = (on: boolean) => {
  if (on) process.env.LK_TG_TOKEN = "123:TEST";
  else delete process.env.LK_TG_TOKEN;
};
const wrongCode = (right: string) => (right === "000000" ? "111111" : "000000");

describe.skipIf(!URL)("«Админ»: вход по телефону (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = OWN;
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
      enter: await import("@/app/admin/enter/route"),
      adm: await import("@/lib/admin/session"),
      login: await import("@/lib/admin/login"),
      engine: await import("@/lib/login/engine"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from rate_limits where key like 'admin-enter:%' or key like 'admin-verify:%'`;
    await pg`delete from lk_login_fails where who like 'a:%' or who like 'q:%'`;
    await pg`delete from admin_login_codes`;
    await pg`delete from admin_audit_log where action like 'admin.login%'`;
    await pg`delete from lk_tg_contacts where phone like ${PHONE_PREFIX + "%"}`;
    sent.length = 0;
  };
  beforeEach(async () => {
    await clean();
    bot(true);
    admins([]);
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: unknown, init?: { body?: string }) => {
        if (String(input).startsWith("https://api.telegram.org/")) {
          sent.push(JSON.parse(init?.body ?? "{}") as Sent);
          return new Response(JSON.stringify({ ok: true }), { headers: { "content-type": "application/json" } });
        }
        return realFetch(input as Request);
      }),
    );
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    bot(false);
    delete process.env.ADMIN_PHONES;
    delete process.env.ADMIN_CODES;
  });
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("администратор: код в бота → вход: cookie «Админ» настоящая, ведёт в «Партнёры»; код в базе только подписью и второй раз не работает; в журнале номер без середины", async () => {
    const phone = newPhone();
    const chat = newChat();
    admins([phone]);
    await connect(phone, chat);
    const r = await ask(pretty(phone));
    expect(r.status).toBe(200);
    expect(await r.json()).toEqual({ state: "sent" });
    const code = codeSentTo(chat);
    expect(sent.at(-1)!.text).toContain("10 минут");
    const [row] = await pg`select code_hash, who from admin_login_codes order by id desc limit 1`;
    expect(row!.code_hash).toMatch(/^[0-9a-f]{64}$/);
    expect(row!.code_hash).not.toContain(code);
    expect(row!.who).toMatch(/^a:[0-9a-f]{24}$/);
    const ok = await enter(phone, code, "tg");
    expect(ok.status).toBe(200);
    expect(await ok.json()).toEqual({ ok: true, next: "/admin/partners" });
    const token = cookieOf(ok)!;
    expect(ok.headers.get("set-cookie")).toMatch(/HttpOnly; SameSite=Lax; Max-Age=7200/);
    expect(L.adm.verifyAdminToken(token, Date.now())).toBe(true);
    expect(await L.adm.adminTokenLive(token, Date.now())).toBe(true);
    expect((await enter(phone, code, "tg")).status).toBe(401);   // код разовый
    const [log] = await pg`select detail from admin_audit_log where action = 'admin.login' order by id desc limit 1`;
    expect(JSON.stringify(log!.detail)).not.toContain(phone);
    expect(log!.detail).toMatchObject({ kind: "tg" });
  });

  it("постоянный код из ADMIN_CODES входит; неверный и телефон без пары — нет; одно поле кода: постоянный код проходит и в поле «из бота» (Z177-n53), телефон без пары — нет", async () => {
    const a = newPhone();
    const b = newPhone();
    admins([a, b], { [a]: "123456" });
    const ok = await enter(pretty(a), "123456", "perm");
    expect(ok.status).toBe(200);
    expect(L.adm.verifyAdminToken(cookieOf(ok), Date.now())).toBe(true);
    expect((await enter(a, "123457", "perm")).status).toBe(401);
    expect((await enter(b, "123456", "perm")).status).toBe(401);   // у b постоянного кода нет
    expect((await enter(a, "123456", "tg")).status).toBe(200);     // Z177-n53: поле кода принимает любой годный код — постоянный тоже
    expect((await enter(b, "123456", "tg")).status).toBe(401);     // а чужому телефону постоянный код a не подходит в любом поле
  });

  it("чужой телефон: запрос кода отвечает так же, ничего не шлёт и не пишет; неверный ответ одинаков для настоящего и чужого", async () => {
    const real = newPhone();
    const stranger = newPhone();
    admins([real], { [real]: "123456" });
    await connect(real, newChat());
    await connect(stranger, newChat());
    const r1 = await ask(stranger);
    expect(await r1.json()).toEqual({ state: "sent" });
    expect(sent).toHaveLength(0);
    expect((await pg`select count(*)::int as n from admin_login_codes`)[0]!.n).toBe(0);
    const bad = await enter(real, "654321", "perm");
    const badStranger = await enter(stranger, "654321", "perm");
    expect(bad.status).toBe(401);
    expect(badStranger.status).toBe(401);
    expect(await badStranger.json()).toEqual(await bad.json());
    expect((await enter(stranger, "123456", "perm")).status).toBe(401);
  });

  it("пять неверных подряд с одного адреса закрывают вход этому адресу на 15 минут, даже верный код не пускает; другой адрес входит; чужой телефон закрывается так же", async () => {
    const phone = newPhone();
    const stranger = newPhone();
    admins([phone], { [phone]: "123456" });
    const mine = ip();
    for (let i = 1; i <= 4; i++) expect((await enter(phone, wrongCode("123456"), "perm", mine)).status).toBe(401);
    expect((await enter(phone, wrongCode("123456"), "perm", mine)).status).toBe(429);
    expect((await enter(phone, "123456", "perm", mine)).status).toBe(429);
    expect((await enter(phone, "123456", "perm", ip())).status).toBe(200);   // чужой адрес администратора не закрывает
    const other = ip();
    for (let i = 1; i <= 4; i++) expect((await enter(stranger, "000000", "perm", other)).status).toBe(401);
    expect((await enter(stranger, "000000", "perm", other)).status).toBe(429);   // у чужого телефона то же закрытие: по ответам не отличить
    // метки «Админ» — `a:` (настоящий администратор) и `q:` (другого такого нет); у наших двух телефонов нет счёта под метками кабинета партнёра (`s:`/`p:`) — база общая, чужие строки не смотрим
    const tegi = [L.engine.tag("admin-phone", phone), L.engine.tag("admin-phone", stranger)];
    const rows = (await pg`select distinct who from lk_login_fails where substr(who, 3) in ${pg(tegi)}`).map((x) => String(x.who));
    expect(rows.sort()).toEqual([`a:${tegi[0]}`, `q:${tegi[1]}`].sort());
  });

  it("50 неверных за сутки с разных адресов закрывают вход администратору на час (всем адресам), запись admin.login.flood", async () => {
    const phone = newPhone();
    admins([phone], { [phone]: "123456" });
    for (let i = 0; i < L.engine.DAY_FAILS_MAX; i++) await enter(phone, "000000", "perm", ip());
    const r = await enter(phone, "123456", "perm", ip());
    expect(r.status).toBe(429);
    expect(r.headers.get("set-cookie")).toBeNull();
    const [row] = await pg`select detail from admin_audit_log where action = 'admin.login.flood' limit 1`;
    expect(row!.detail).toMatchObject({ fails: L.engine.DAY_FAILS_MAX, lockMinutes: L.engine.DAY_LOCK_MINUTES });
    expect(JSON.stringify(row!.detail)).not.toContain(phone);
    await pg`update lk_login_fails set locked_until = now() - interval '1 minute' where kind = 'day'`;
    expect((await enter(phone, "123456", "perm", ip())).status).toBe(200);   // час прошёл — вход открыт
  });

  // Числа из слов владельца — литералами, а не константами кода: правка константы без слова владельца должна краснеть.
  const minutesLeft = async (who: string, kind: string): Promise<number> =>
    Number((await pg`select extract(epoch from locked_until - now()) / 60 as m from lk_login_fails where who = ${who} and kind = ${kind} and locked_until is not null limit 1`)[0]?.m);

  it("числа входа закреплены: пятая неверная закрывает пару ровно на 15 минут (четвёртая — ещё нет)", async () => {
    const phone = newPhone();
    admins([phone], { [phone]: "123456" });
    const mine = ip();
    for (let i = 1; i <= 4; i++) expect((await enter(phone, "000000", "perm", mine)).status).toBe(401);
    expect(await pg`select 1 from lk_login_fails where who = ${"a:" + L.engine.tag("admin-phone", phone)} and locked_until is not null`).toHaveLength(0);
    expect((await enter(phone, "000000", "perm", mine)).status).toBe(429);
    const m = await minutesLeft("a:" + L.engine.tag("admin-phone", phone), "perm");
    expect(m).toBeGreaterThan(14);
    expect(m).toBeLessThanOrEqual(15);
  });

  it("числа входа закреплены: 49 неверных за сутки — ещё 401, пятидесятая закрывает вход человеку ровно на час; запись в журнал с этими числами", async () => {
    const phone = newPhone();
    admins([phone], { [phone]: "123456" });
    for (let i = 1; i <= 49; i++) expect((await enter(phone, "000000", "perm", ip())).status).toBe(401);
    expect((await enter(phone, "000000", "perm", ip())).status).toBe(429);
    const m = await minutesLeft("a:" + L.engine.tag("admin-phone", phone), "day");
    expect(m).toBeGreaterThan(59);
    expect(m).toBeLessThanOrEqual(60);
    const [row] = await pg`select detail from admin_audit_log where action = 'admin.login.flood' limit 1`;
    expect(row!.detail).toMatchObject({ fails: 50, lockMinutes: 60 });
  });

  it("числа входа закреплены: проверка кода — 30 за 10 минут с адреса, 31-я → 429 rate с Retry-After; другой адрес не задет", async () => {
    const me = ip();
    for (let i = 1; i <= 30; i++) expect((await enter(newPhone(), "000000", "perm", me)).status).toBe(401);
    const r = await enter(newPhone(), "000000", "perm", me);
    expect(r.status).toBe(429);
    expect(((await r.json()) as { error: string }).error).toBe("rate");
    expect(Number(r.headers.get("retry-after"))).toBeGreaterThan(0);
    expect((await enter(newPhone(), "000000", "perm", ip())).status).toBe(401);
  });

  it("суточный потолок одинаков для любого номера: после 50 неверных настоящий и чужой телефон отвечают одинаково (429), по ответу админа не отличить; в журнал — только настоящий", async () => {
    const real = newPhone();
    const stranger = newPhone();
    admins([real], { [real]: "123456" });
    const answers = async (phone: string) => {
      const out: string[] = [];
      for (let i = 0; i < 52; i++) {
        const r = await enter(phone, "000000", "perm", ip());
        out.push(`${r.status} ${JSON.stringify(await r.json())}`);
      }
      return out;
    };
    const a = await answers(real);
    const b = await answers(stranger);
    expect(b).toEqual(a);
    expect(a[48]).toMatch(/^401 /);
    expect(a[49]).toMatch(/^429 /);
    expect(a[51]).toMatch(/^429 /);
    expect((await enter(stranger, "000000", "perm", ip())).status).toBe(429);   // и верный код у чужого, и у настоящего — тот же отказ
    expect((await enter(real, "123456", "perm", ip())).status).toBe(429);
    expect(await pg`select 1 from lk_login_fails where kind = 'day' and who = ${"q:" + L.engine.tag("admin-phone", stranger)} and locked_until > now()`).toHaveLength(1);
    const floods = await pg`select detail from admin_audit_log where action = 'admin.login.flood'`;
    expect(floods).toHaveLength(1);
    expect(JSON.stringify(floods[0]!.detail)).not.toContain(stranger);
  });

  it("без ADMIN_PHONES входить некому; без ключа на сервере — тоже; без бота запрос кода отвечает no_bot", async () => {
    const phone = newPhone();
    admins([], { [phone]: "123456" });
    expect((await enter(phone, "123456", "perm")).status).toBe(401);
    admins([phone], { [phone]: "123456" });
    const saved = process.env.TRIAL_OWN_KEY;
    process.env.TRIAL_OWN_KEY = "short";
    try {
      expect((await enter(phone, "123456", "perm")).status).toBe(401);
    } finally {
      process.env.TRIAL_OWN_KEY = saved;
    }
    bot(false);
    expect(await (await ask(phone)).json()).toEqual({ state: "no_bot" });
    bot(true);
    expect((await enter(phone, "123456", "perm")).status).toBe(200);
  });

  it("код из бота: не чаще раза в минуту, живых не больше трёх, срок 10 минут; просроченный не входит", async () => {
    const phone = newPhone();
    const chat = newChat();
    admins([phone]);
    await connect(phone, chat);
    await ask(phone);
    await ask(phone);
    expect(sent.filter((x) => x.chat_id === chat)).toHaveLength(1);   // второй запрос в ту же минуту кода не шлёт
    const [row] = await pg`select extract(epoch from expires_at - created_at)::float as ttl from admin_login_codes order by id desc limit 1`;
    expect(Math.round(row!.ttl)).toBe(600);
    await pg`update admin_login_codes set expires_at = now() - interval '1 second'`;
    expect((await enter(phone, codeSentTo(chat), "tg")).status).toBe(401);
    for (let i = 0; i < 4; i++) {
      await pg`update admin_login_codes set created_at = now() - interval '2 minutes' where used_at is null`;
      await ask(phone);
    }
    expect((await pg`select count(*)::int as n from admin_login_codes where used_at is null and expires_at > now()`)[0]!.n).toBeLessThanOrEqual(3);
  });

  it("форма и ручка: ключа владельца нет; чужой Origin 403; тело не JSON или огромное 400; «Выйти» отзывает вход как прежде; старая ссылка с ключом не входит", async () => {
    const phone = newPhone();
    admins([phone], { [phone]: "123456" });
    const form = await L.enter.POST(new Request("https://x.test/admin/enter", { method: "POST", headers: { "x-forwarded-for": ip() }, body: new URLSearchParams({ o: OWN }) }));
    expect(form.status).toBe(400);
    expect(form.headers.get("set-cookie")).toBeNull();
    expect((await post({ action: "verify", phone, code: "123456", kind: "perm" }, { origin: "https://evil.example" })).status).toBe(403);
    const big = await L.enter.POST(new Request("https://x.test/admin/enter", { method: "POST", headers: { "x-forwarded-for": ip(), "content-length": "5000", "content-type": "application/json" }, body: "{}" }));
    expect(big.status).toBe(400);
    expect((await post({ action: "что-то" })).status).toBe(400);
    expect((await ask("не телефон")).status).toBe(400);
    const get = await L.enter.GET(new Request(`https://x.test/admin/enter?o=${OWN}`));
    expect(get.status).toBe(303);
    expect(get.headers.get("location")).toBe("/admin/vhod");
    const token = cookieOf(await enter(phone, "123456", "perm"))!;
    expect(await L.adm.adminTokenLive(token, Date.now())).toBe(true);
    const exit = await import("@/app/admin/exit/route");
    await exit.POST(new Request("https://x.test/admin/exit", { method: "POST", headers: { cookie: `${L.adm.ADMIN_COOKIE}=${token}` } }));
    expect(await L.adm.adminTokenLive(token, Date.now())).toBe(false);
  });

  it("11-й запрос кода с адреса за 10 минут → 429 с Retry-After; на пару «адрес + телефон» 5 за 15 минут", async () => {
    const phone = newPhone();
    admins([phone]);
    const me = ip();
    for (let i = 0; i < 5; i++) expect((await ask(phone, me)).status).toBe(200);
    const r = await ask(phone, me);
    expect(r.status).toBe(429);
    expect(Number(r.headers.get("retry-after"))).toBeGreaterThan(0);
    expect((await ask(phone, ip())).status).toBe(200);   // с другого адреса — свой счёт
  });
});

describe("вход «Админ»: разбор списков службы", () => {
  it("ADMIN_PHONES: любые записи телефона, без повторов, мусор пропускается; пусто — никого", async () => {
    const { adminPhones } = await import("@/lib/admin/login");
    expect([...adminPhones({ ADMIN_PHONES: "+7 (999) 123-45-67, 89991234567;мусор 7 999 000-00-01" } as unknown as NodeJS.ProcessEnv)].sort()).toEqual(["79991234567", "79990000001"].sort());
    expect(adminPhones({} as unknown as NodeJS.ProcessEnv).size).toBe(0);
    expect(adminPhones({ ADMIN_PHONES: "  ,, ; " } as unknown as NodeJS.ProcessEnv).size).toBe(0);
  });
});
