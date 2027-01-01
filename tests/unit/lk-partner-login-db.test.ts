import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Вход партнёра в кабинет по телефону на НАСТОЯЩЕЙ Postgres (T-20261223-lk-dizajn, правка 1, владелец TG 5225/5226):
// телефон → код в Телеграм-бот (10 минут, один раз) или постоянный 6-значный код → cookie → «кто вошёл».
// По ответам нельзя узнать, подключён ли телефон; пять неверных подряд закрывают вход на 15 минут; остановленный партнёр не входит;
// бот принимает только СВОЙ контакт человека и только с верным секретом вебхука; чужой Origin — 403.
// Телеграм подменён: `fetch` к api.telegram.org записывает сообщения. Гоняется только при TEST_DATABASE_URL, иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const P = "lklg-";
const PHONE_PREFIX = "7999";   // все телефоны теста — 7999XXXXXXX, чистим по нему

type Lib = {
  login: typeof import("@/app/api/lk/login/route");
  verify: typeof import("@/app/api/lk/login/verify/route");
  webhook: typeof import("@/app/api/lk/tg/webhook/route");
  session: typeof import("@/app/api/lk/session/route");
  access: typeof import("@/lib/admin/login-access");
  pkg: typeof import("@/lib/admin/package");
  lk: typeof import("@/lib/lk/session");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;

type Sent = { chat_id: number; text: string; reply_markup?: unknown };
const sent: Sent[] = [];
const realFetch = globalThis.fetch;

// у каждого запроса свой «адрес» и телефон, иначе счётчики попыток (они в базе) мешают повторам
// Адреса выдаются по порядку, а не случайно: со случайными два «разных» адреса совпадали примерно раз в сто прогонов,
// и запрос, который должен пройти, получал 429 (красный CI main 4aa4bf57). Счётчики частоты чистятся перед каждым тестом,
// адреса не повторяются на весь файл (62 500 штук).
let ipSeq = 0;
const ip = () => `198.51.${1 + Math.floor(ipSeq / 250) % 250}.${1 + (ipSeq++ % 250)}`;
let seq = 0;
const newPhone = (): string => `${PHONE_PREFIX}${String(Date.now() % 1_000_000).padStart(6, "0").slice(-4)}${String(seq++).padStart(3, "0")}`;
const pretty = (p: string) => `+${p[0]} ${p.slice(1, 4)} ${p.slice(4, 7)}-${p.slice(7, 9)}-${p.slice(9)}`;
const post = (route: { POST: (r: Request) => Promise<Response> }, url: string, body: unknown, headers: Record<string, string> = {}, addr = ip()) =>
  route.POST(new Request(url, { method: "POST", headers: { "content-type": "application/json", "x-forwarded-for": addr, ...headers }, body: JSON.stringify(body) }));
const ask = (phone: unknown, extra: Record<string, string> = {}, addr = ip()) => post(L.login, "https://x.test/api/lk/login", { phone }, extra, addr);
const enter = (phone: unknown, code: unknown, kind: string, extra: Record<string, string> = {}, addr = ip()) =>
  post(L.verify, "https://x.test/api/lk/login/verify", { phone, code, kind }, extra, addr);
const whoami = (cookie: string | null) => L.session.GET(new Request("https://x.test/api/lk/session", { headers: cookie ? { cookie } : {} }));
const cookieOf = (r: Response): string | null => {
  const sc = r.headers.get("set-cookie");
  return sc ? sc.split(";")[0]! : null;
};
/** Код из последнего сообщения бота в этот чат. */
/** «Прошло больше 192 с и 10 минут»: коды старше промежутка сайта, счёт запросов за 10 минут обнулён (сами правила — `lk-login-code-resend.test.ts`). */
const reopen = async () => {
  await pg`update lk_login_codes set created_at = now() - interval '193 seconds'`;
  await pg`delete from rate_limits where key like 'lk-code:%'`;
};
const codeSentTo = (chat: number): string => {
  const m = [...sent].reverse().find((x) => x.chat_id === chat && /од для входа/.test(x.text));
  const c = m && /<code>(\d{6})<\/code>/.exec(m.text)?.[1];
  if (!c) throw new Error("нет кода для чата " + chat);
  return c;
};
const tgUpdate = (body: unknown, secret: string | null = "whsec") =>
  L.webhook.POST(new Request("https://x.test/api/lk/tg/webhook", { method: "POST", headers: { "content-type": "application/json", ...(secret ? { "x-telegram-bot-api-secret-token": secret } : {}) }, body: JSON.stringify(body) }));
/** Человек открыл бота и поделился СВОИМ номером. */
const share = (phone: string, chat: number) => tgUpdate({ message: { chat: { id: chat, type: "private" }, from: { id: chat }, contact: { phone_number: `+${phone}`, user_id: chat } } });
let chatSeq = 700_000;
const newChat = () => ++chatSeq;

async function partner(id: string, name: string, phone: string | null, o: { stopped?: boolean } = {}) {
  await pg`insert into partners (id, name, mode, phone, stopped) values (${id}, ${name}, 'live', ${phone}, ${o.stopped ?? false})`;
}
const staffOf = async (phone: string) => (await pg`select id::int as id, login_fails, locked_until, code_hash from partner_staff where phone = ${phone}`)[0];

function bot(on: boolean) {
  if (on) {
    process.env.LK_TG_TOKEN = "123:TEST";
    process.env.LK_TG_BOT = "remlab_lk_test_bot";
    process.env.LK_TG_WEBHOOK_SECRET = "whsec";
  } else {
    delete process.env.LK_TG_TOKEN;
    delete process.env.LK_TG_BOT;
    delete process.env.LK_TG_WEBHOOK_SECRET;
  }
}

describe.skipIf(!URL)("кабинет партнёра: вход по телефону (real postgres)", () => {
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
      verify: await import("@/app/api/lk/login/verify/route"),
      webhook: await import("@/app/api/lk/tg/webhook/route"),
      session: await import("@/app/api/lk/session/route"),
      access: await import("@/lib/admin/login-access"),
      pkg: await import("@/lib/admin/package"),
      lk: await import("@/lib/lk/session"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    // счётчики ошибок входа: свои (по сотрудникам этого теста) и по несуществующим телефонам («p:…»); телефоны и адреса в тестах повторяются между прогонами
    await pg`delete from rate_limits where key like 'lk-login:%' or key like 'lk-verify:%' or key like 'lk-code:%'`;   // телефоны тестов повторяются между быстрыми прогонами — старые счётчики частоты мешают
    await pg`delete from lk_login_fails where who like 'p:%' or who in (select 's:' || id from partner_staff where partner_id like ${P + "%"} or partner_id in (select id from partners where name like '% lklg'))`;
    await pg`delete from lk_login_codes where staff_id in (select id from partner_staff where partner_id like ${P + "%"} or partner_id in (select id from partners where name like '% lklg'))`;
    await pg`delete from partner_staff where partner_id like ${P + "%"} or partner_id in (select id from partners where name like '% lklg')`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"} or partner_id in (select id from partners where name like '% lklg')`;
    await pg`delete from admin_audit_log where partner_id like ${P + "%"} or partner_id in (select id from partners where name like '% lklg')`;
    await pg`delete from partners where id like ${P + "%"} or name like '% lklg'`;
    await pg`delete from lk_tg_contacts where phone like ${PHONE_PREFIX + "%"}`;
    sent.length = 0;
  };
  beforeEach(async () => {
    await clean();
    bot(true);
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
  });
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("телефон из «Партнёры» → бот подключён → код в Телеграм → вход: cookie, партнёр виден; код в базе только подписью, второй раз не сработает", async () => {
    const phone = newPhone();
    const chat = newChat();
    await partner(P + "a", "Сайт «Квартиры 24»", phone);
    await share(phone, chat);
    const r = await ask(pretty(phone));   // любая привычная запись телефона
    expect(r.status).toBe(200);
    expect(await r.json()).toEqual({ state: "sent" });
    const code = codeSentTo(chat);
    expect(sent.at(-1)!.text).toContain("10 минут");
    const [row] = await pg`select code_hash, extract(epoch from expires_at - created_at)::float as ttl from lk_login_codes order by id desc limit 1`;
    expect(row!.code_hash).toMatch(/^[0-9a-f]{64}$/);
    expect(Math.round(row!.ttl)).toBe(600);

    const go = await enter(pretty(phone), code, "tg");
    expect(go.status).toBe(200);
    expect(await go.json()).toEqual({ ok: true, next: "/lk/limit" });
    const cookie = cookieOf(go)!;
    expect(cookie).toContain(L.lk.LK_COOKIE);
    expect(await (await whoami(cookie)).json()).toEqual({ partner: { id: P + "a", name: "Сайт «Квартиры 24»" }, role: "admin" });
    expect((await enter(phone, code, "tg")).status).toBe(401);   // одноразовый
  });

  it("Z177-Б: вход с `next` ведёт на свой путь (/try, /try/<id>/open, /lk/…); чужой адрес и петля — «домой» /lk/limit", async () => {
    const chat = newChat();
    const phone = newPhone();
    await partner(P + "nx", "Сайт «Возврат»", phone);
    await share(phone, chat);
    const goNext = async (next: unknown): Promise<unknown> => {
      expect((await ask(phone)).status).toBe(200);
      const r = await post(L.verify, "https://x.test/api/lk/login/verify", { phone, code: codeSentTo(chat), kind: "tg", next }, {}, ip());
      expect(r.status).toBe(200);
      return ((await r.json()) as { next: string }).next;
    };
    expect(await goNext("/try")).toBe("/try");
    await reopen();   // код с сайта — не чаще раза в 192 с (Z3423)
    expect(await goNext("/try/abc123/open")).toBe("/try/abc123/open");
    await reopen();
    expect(await goNext("https://evil.example/try")).toBe("/lk/limit");
    await reopen();
    expect(await goNext("//evil.example")).toBe("/lk/limit");
    await reopen();
    expect(await goNext("/lk/vhod")).toBe("/lk/limit");
  });

  it("новый код гасит прежний; просроченный (больше 10 минут) не входит", async () => {
    const phone = newPhone();
    const chat = newChat();
    await partner(P + "b", "Б", phone);
    await share(phone, chat);
    await ask(phone);
    const first = codeSentTo(chat);
    await ask(phone);   // меньше минуты: новый код не шлём (чужой запрос не мешает человеку набрать первый)
    expect(sent.filter((x) => /од для входа/.test(x.text))).toHaveLength(1);
    await reopen();
    await ask(phone);
    const second = codeSentTo(chat);
    expect(second).not.toBe(first);
    expect((await enter(phone, first, "tg")).status).toBe(200);   // прежний живой код не погашен новым запросом
    await pg`update lk_login_codes set expires_at = now() - interval '1 second'`;
    expect((await enter(phone, second, "tg")).status).toBe(401);
  });

  it("живых кодов из бота не больше трёх: четвёртый гасит самый старый", async () => {
    const phone = newPhone();
    const chat = newChat();
    await partner(P + "b3", "Три кода", phone);
    await share(phone, chat);
    const codes: string[] = [];
    for (let i = 0; i < 4; i++) {
      await reopen();
      await ask(phone);
      codes.push(codeSentTo(chat));
    }
    expect((await enter(phone, codes[0]!, "tg")).status).toBe(401);
    expect((await enter(phone, codes[3]!, "tg")).status).toBe(200);
    expect((await enter(phone, codes[1]!, "tg")).status).toBe(200);
  });

  it("ответ одинаков для неизвестного телефона, подключённого и неподключённого к боту (по нему телефон не угадать); без бота на сервере — «только постоянный код»", async () => {
    const known = newPhone();
    const unbound = newPhone();
    const chat = newChat();
    await partner(P + "c", "Подключён", known);
    await partner(P + "d", "Не открывал бота", unbound);
    await share(known, chat);
    const a = await (await ask(newPhone())).json();   // такого телефона нет
    const b = await (await ask(known)).json();
    expect(a).toEqual({ state: "sent" });
    expect(b).toEqual(a);
    expect(sent.filter((x) => /од для входа/.test(x.text))).toHaveLength(1);   // чужому — ничего не ушло
    const c = await ask(unbound);   // настоящий телефон, бот не открыт: раньше «need_bot» выдавал, что телефон есть
    expect(c.status).toBe(200);
    expect(await c.json()).toEqual(a);
    expect(Object.keys(await (await ask(newPhone())).json())).toEqual(Object.keys(a));
    bot(false);
    expect(await (await ask(newPhone())).json()).toEqual({ state: "no_bot" });
  });

  it("постоянный код: админ выдаёт, виден один раз, в базе подпись; вход без бота; новый код отменяет прежний; в журнале кода нет", async () => {
    const phone = newPhone();
    await partner(P + "e", "Постоянный", phone);
    bot(false);   // бота нет — постоянный код работает
    const g1 = await L.access.issueAccessCode(P + "e", "t");
    expect(g1.ok).toBe(true);
    const code = (g1 as { code: string }).code;
    expect(code).toMatch(/^\d{6}$/);
    const st = await staffOf(phone);
    expect(st!.code_hash).toMatch(/^[0-9a-f]{64}$/);
    expect(st!.code_hash).not.toContain(code);
    const go = await enter(phone, code, "perm");
    expect(go.status).toBe(200);
    expect(((await (await whoami(cookieOf(go))).json()) as { partner: { id: string } }).partner.id).toBe(P + "e");
    expect((await enter(phone, code, "tg")).status).toBe(200);   // Z177-n53: поле кода принимает любой годный код — постоянный тоже
    let g2 = (await L.access.issueAccessCode(P + "e", "t")) as { code: string };
    while (g2.code === code) g2 = (await L.access.issueAccessCode(P + "e", "t")) as { code: string };   // раз в миллион выпадет тот же
    expect((await enter(phone, code, "perm")).status).toBe(401);
    expect((await enter(phone, g2.code, "perm")).status).toBe(200);
    const audit = await pg`select detail::text as d from admin_audit_log where partner_id = ${P + "e"} and action = 'partner.code'`;
    expect(audit.length).toBeGreaterThanOrEqual(2);
    expect(audit.every((x) => !x.d!.includes(code) && !x.d!.includes(g2.code))).toBe(true);
  });

  it("пять неверных подряд закрывают вход на 15 минут, даже верный код не пускает; потом работает; чужой телефон — тот же ответ «неверно»", async () => {
    const phone = newPhone();
    await partner(P + "f", "Перебор", phone);
    const code = ((await L.access.issueAccessCode(P + "f", "t")) as { code: string }).code;
    const wrong = code === "000000" ? "111111" : "000000";
    const A = "198.51.100.7";
    for (let i = 0; i < 4; i++) expect((await enter(phone, wrong, "perm", {}, A)).status).toBe(401);
    const fifth = await enter(phone, wrong, "perm", {}, A);
    expect(fifth.status).toBe(429);
    expect(await fifth.json()).toEqual({ error: "locked" });
    expect((await enter(phone, code, "perm", {}, A)).status).toBe(429);
    await pg`update lk_login_fails set locked_until = now() - interval '1 second' where who = ${"s:" + (await staffOf(phone))!.id}`;
    expect((await enter(phone, code, "perm", {}, A)).status).toBe(200);
    const left = await pg`select 1 from lk_login_fails where who = ${"s:" + (await staffOf(phone))!.id} and kind = 'perm'`;
    expect(left).toHaveLength(0);   // верный вход обнуляет счётчик пары
    const none = await enter(newPhone(), wrong, "perm");
    expect(none.status).toBe(401);
    expect(await none.json()).toEqual({ error: "bad" });
  });

  // Дыра 5 (Z130): счёт по паре «сотрудник + адрес», а не по человеку.
  it("с адреса A пять неверных закрывают вход адресу A, а с адреса B верный код входит (раньше закрывалось всем)", async () => {
    const phone = newPhone();
    await partner(P + "j", "Чужой перебор", phone);
    const code = ((await L.access.issueAccessCode(P + "j", "t")) as { code: string }).code;
    const wrong = code === "000000" ? "111111" : "000000";
    const A = "198.51.100.11";
    const B = "198.51.100.12";
    for (let i = 0; i < 4; i++) expect((await enter(phone, wrong, "perm", {}, A)).status).toBe(401);
    expect((await enter(phone, wrong, "perm", {}, A)).status).toBe(429);
    expect((await enter(phone, code, "perm", {}, A)).status).toBe(429);   // A закрыт, даже верный код
    const fromB = await enter(phone, code, "perm", {}, B);
    expect(fromB.status).toBe(200);   // партнёр с другого адреса входит
    expect(cookieOf(fromB)).toContain(L.lk.LK_COOKIE);
    expect(JSON.stringify(await pg`select who, ip_hash from lk_login_fails`)).not.toContain(A);   // адрес открытым текстом не хранится
  });

  it("неверные ответы одинаковы для телефона, которого нет, и настоящего: один вид, тот же счёт, то же закрытие", async () => {
    const real = newPhone();
    const ghost = newPhone();
    await partner(P + "k", "Настоящий", real);
    const code = ((await L.access.issueAccessCode(P + "k", "t")) as { code: string }).code;
    const wrong = code === "000000" ? "111111" : "000000";
    const trace = async (phone: string, addr: string) => {
      const out: Array<{ status: number; body: unknown }> = [];
      for (let i = 0; i < 6; i++) {
        const r = await enter(phone, wrong, "perm", {}, addr);
        out.push({ status: r.status, body: await r.json() });
      }
      return out;
    };
    const a = await trace(real, "198.51.100.21");
    const b = await trace(ghost, "198.51.100.22");
    expect(b).toEqual(a);
    expect(a.map((x) => x.status)).toEqual([401, 401, 401, 401, 429, 429]);
    // запрос кода: настоящий (бот не открыт), настоящий с ботом и несуществующий отвечают одинаково
    const bound = newPhone();
    const chat = newChat();
    await partner(P + "l", "С ботом", bound);
    await share(bound, chat);
    const r1 = await ask(real, {}, "198.51.100.31");
    const r2 = await ask(bound, {}, "198.51.100.32");
    const r3 = await ask(ghost, {}, "198.51.100.33");
    expect([r1.status, r2.status, r3.status]).toEqual([200, 200, 200]);
    const j1 = await r1.json();
    expect(await r2.json()).toEqual(j1);
    expect(await r3.json()).toEqual(j1);
  });

  it("верный код из бота входит, когда постоянный код этому адресу закрыт (счётчики раздельные)", async () => {
    const phone = newPhone();
    const chat = newChat();
    await partner(P + "m", "Два способа", phone);
    await share(phone, chat);
    const perm = ((await L.access.issueAccessCode(P + "m", "t")) as { code: string }).code;
    const wrong = perm === "000000" ? "111111" : "000000";
    const A = "198.51.100.41";
    for (let i = 0; i < 5; i++) await enter(phone, wrong, "perm", {}, A);
    expect((await enter(phone, perm, "perm", {}, A)).status).toBe(429);
    await ask(phone, {}, A);
    const tg = codeSentTo(chat);
    expect((await enter(phone, tg, "tg", {}, A)).status).toBe(200);
  });

  it("суточный потолок сотрудника: 50 неверных с разных адресов закрывают вход всем на час, запись login.flood; новый код от владельца снимает", async () => {
    const phone = newPhone();
    await partner(P + "n", "Распределённый перебор", phone);
    const code = ((await L.access.issueAccessCode(P + "n", "t")) as { code: string }).code;
    const wrong = code === "000000" ? "111111" : "000000";
    for (let i = 0; i < 49; i++) expect((await enter(phone, wrong, "perm", {}, `203.0.113.${i + 1}`)).status).toBe(401);
    expect((await enter(phone, code, "perm", {}, "203.0.113.200")).status).toBe(200);   // 49 — потолок ещё не достигнут
    const last = await enter(phone, wrong, "perm", {}, "203.0.113.150");
    expect(last.status).toBe(429);
    expect((await enter(phone, code, "perm", {}, "203.0.113.201")).status).toBe(429);   // закрыто всем адресам
    const log = await pg`select detail from admin_audit_log where partner_id = ${P + "n"} and action = 'login.flood'`;
    expect(log).toHaveLength(1);
    const fresh = ((await L.access.issueAccessCode(P + "n", "t")) as { code: string }).code;
    expect((await enter(phone, fresh, "perm", {}, "203.0.113.202")).status).toBe(200);
  });

  it("Z139: успешный вход ставит «последний вход» сотрудника; неверный код — нет", async () => {
    const phone = newPhone();
    await partner(P + "ll", "Последний вход", phone);
    const code = ((await L.access.issueAccessCode(P + "ll", "t")) as { code: string }).code;
    expect((await enter(phone, "000000" === code ? "111111" : "000000", "perm")).status).toBe(401);
    expect((await pg`select last_login_at from partner_staff where phone = ${phone}`)[0]!.last_login_at).toBeNull();
    expect((await enter(phone, code, "perm")).status).toBe(200);
    expect((await pg`select last_login_at from partner_staff where phone = ${phone}`)[0]!.last_login_at).not.toBeNull();
  });

  it("остановленный партнёр входит и читает (Р2: чтение 200, изменения 403), выключенный сотрудник не входит; вошедший вылетает сразу", async () => {
    const phone = newPhone();
    await partner(P + "g", "Стоп", phone);
    const code = ((await L.access.issueAccessCode(P + "g", "t")) as { code: string }).code;
    const cookie = cookieOf(await enter(phone, code, "perm"))!;
    expect((await whoami(cookie)).status).toBe(200);
    await pg`update partners set stopped = true where id = ${P + "g"}`;
    expect((await whoami(cookie)).status).toBe(200);   // Р2 (28.12): остановленная компания — чтение 200, изменение 403 company_stopped
    expect((await enter(phone, code, "perm")).status).toBe(200);        // но войти и смотреть готовое он может (Z134, ❓2)
    await pg`update partners set stopped = false where id = ${P + "g"}`;
    await pg`update partner_staff set active = false where phone = ${phone}`;
    expect((await whoami(cookie)).status).toBe(401);
    expect((await enter(phone, code, "perm")).status).toBe(401);
  });

  it("бот: только свой контакт; чужой контакт и неверный секрет не подключают; без токена — 404; без секрета в заголовке — 403", async () => {
    const phone = newPhone();
    const chat = newChat();
    await partner(P + "h", "Бот", phone);
    const own = { message: { chat: { id: chat, type: "private" }, from: { id: chat }, contact: { phone_number: `+${phone}`, user_id: chat } } };
    // чужой контакт: человек прислал номер другого (user_id не его)
    await tgUpdate({ message: { chat: { id: chat, type: "private" }, from: { id: chat }, contact: { phone_number: `+${phone}`, user_id: chat + 1 } } });
    expect(await pg`select 1 from lk_tg_contacts where phone = ${phone}`).toHaveLength(0);
    expect((await tgUpdate(own, "wrong")).status).toBe(403);
    expect((await tgUpdate(own, null)).status).toBe(403);
    expect(await pg`select 1 from lk_tg_contacts where phone = ${phone}`).toHaveLength(0);
    // /start просит поделиться номером кнопкой
    await tgUpdate({ message: { chat: { id: chat, type: "private" }, from: { id: chat }, text: "/start lk" } });
    expect(JSON.stringify(sent.at(-1)!.reply_markup)).toContain("request_contact");
    // свой контакт — подключено
    expect((await tgUpdate(own)).status).toBe(200);
    expect(Number((await pg`select chat_id from lk_tg_contacts where phone = ${phone}`)[0]!.chat_id)).toBe(chat);
    // группа — игнор
    const before = sent.length;
    await tgUpdate({ message: { chat: { id: -5, type: "group" }, from: { id: chat }, text: "/start" } });
    expect(sent.length).toBe(before);
    bot(false);
    expect((await tgUpdate({ message: { chat: { id: chat, type: "private" }, text: "/start" } })).status).toBe(404);
  });

  it("не телефон — 400; чужой Origin — 403; неизвестный вид кода — 400; код не из шести цифр — 401", async () => {
    expect((await ask("abc")).status).toBe(400);
    expect((await ask("")).status).toBe(400);
    expect((await ask(null)).status).toBe(400);
    expect((await ask("+7 900 12")).status).toBe(400);
    expect((await ask(newPhone(), { origin: "https://evil.example" })).status).toBe(403);
    expect((await enter(newPhone(), "123456", "perm", { origin: "https://evil.example" })).status).toBe(403);
    expect((await enter(newPhone(), "123456", "other")).status).toBe(400);
    expect((await enter(newPhone(), "12345", "perm")).status).toBe(401);
    expect((await enter(newPhone(), "abcdef", "tg")).status).toBe(401);
  });

  it("частота: на один вход 3 запроса кода за 10 минут, четвёртый — 429 с Retry-After (Z3423; правило «5 с одного адреса на телефон» теперь шире и не достижимо); с одного адреса — 10 за 10 минут", async () => {
    const phone = newPhone();
    const chat = newChat();
    await partner(P + "i", "Частота", phone);
    await share(phone, chat);
    const same1 = ip();
    for (let i = 0; i < 3; i++) expect((await ask(phone, {}, same1)).status).toBe(200);
    const fourth = await ask(phone, {}, same1);
    expect(fourth.status).toBe(429);
    expect(Number(fourth.headers.get("retry-after"))).toBeGreaterThan(0);
    expect((await ask(phone, {}, ip())).status).toBe(429);   // счёт — на вход (сотрудника), не на адрес: с другого адреса тоже 429 (так задано, Z3423 — в разборе это риск «чужой закрывает вход»)
    expect(sent.filter((x) => /од для входа/.test(x.text))).toHaveLength(1);   // код в бота за эти минуты ушёл один раз
    const same = ip();
    for (let i = 0; i < 10; i++) expect((await ask(newPhone(), {}, same)).status).toBe(200);
    expect((await ask(newPhone(), {}, same)).status).toBe(429);
  });

  it("админ: телефон при создании (плохой — bad_phone, занятый — phone_taken), смена и снятие телефона; без телефона код не выдаётся", async () => {
    const phone = newPhone();
    const made = await L.pkg.createPartner({ name: "Лофт lklg", email: "", size: 10, lowMail: false, vid: "test", phone: pretty(phone) }, "t");
    expect(made.ok).toBe(true);
    const id = (made as { id: string }).id;
    expect((await pg`select phone from partners where id = ${id}`)[0]!.phone).toBe(phone);
    expect(await L.pkg.createPartner({ name: "Другой lklg", email: "", size: 10, lowMail: false, vid: "test", phone: "12" }, "t")).toMatchObject({ ok: false, error: "bad_phone" });
    expect(await L.pkg.createPartner({ name: "Третий lklg", email: "", size: 10, lowMail: false, vid: "test", phone }, "t")).toMatchObject({ ok: false, error: "phone_taken" });
    expect(await L.access.accessInfo(id)).toMatchObject({ ok: true, phone: pretty(phone), tgBound: false, hasCode: false });
    const code = (await L.access.issueAccessCode(id, "t")) as { ok: true; code: string };
    const next = newPhone();
    expect(await L.access.setAccessPhone(id, next, "t")).toEqual({ ok: true });
    expect((await enter(phone, code.code, "perm")).status).toBe(401);   // старый номер больше не входит
    expect((await enter(next, code.code, "perm")).status).toBe(200);    // код остался за человеком
    expect(await L.access.setAccessPhone(id, "", "t")).toEqual({ ok: true });
    expect(await L.access.issueAccessCode(id, "t")).toEqual({ ok: false, error: "no_phone" });
    expect((await enter(next, code.code, "perm")).status).toBe(401);
    expect(await L.access.setAccessPhone(id, "5", "t")).toEqual({ ok: false, error: "bad_phone" });
    expect(await L.access.setAccessPhone("lklg-net", next, "t")).toEqual({ ok: false, error: "not_found" });
  });

  it("Z177-Б: «Админ → Вход в кабинет» — постоянный код ЛЮБОМУ сотруднику и отзыв; список «у кого код»; чужой, без телефона и остановленный — отказ", async () => {
    const phone = newPhone();
    const made = await L.pkg.createPartner({ name: "Агентство lklg", email: "", size: 10, lowMail: false, vid: "test", phone: pretty(phone) }, "t");
    const id = (made as { id: string }).id;
    const other = await L.pkg.createPartner({ name: "Чужая lklg", email: "", size: 10, lowMail: false, vid: "test", phone: pretty(newPhone()) }, "t");
    const otherId = (other as { id: string }).id;
    const agentPhone = newPhone();
    const [ag] = await pg`insert into partner_staff (partner_id, phone, name, role, can_try) values (${id}, ${agentPhone}, 'Иван Агентов', 'agent', true) returning id`;
    const [nop] = await pg`insert into partner_staff (partner_id, phone, name, role) values (${id}, null, 'Без телефона', 'accountant') returning id`;
    const [off] = await pg`insert into partner_staff (partner_id, phone, name, role, active) values (${id}, ${newPhone()}, 'Остановленный', 'accountant', false) returning id`;
    const [alien] = await pg`insert into partner_staff (partner_id, phone, name, role) values (${otherId}, ${newPhone()}, 'Чужой', 'accountant') returning id`;
    const agentId = Number(ag!.id);

    const info0 = (await L.access.accessInfo(id)) as { ok: true; staff: { id: number; role: string; roleLabel: string; hasCode: boolean; codeAt: string | null }[] };
    expect(info0.staff.map((x) => [x.role, x.hasCode])).toEqual(expect.arrayContaining([["agent", false], ["accountant", false]]));
    expect(info0.staff.find((x) => x.id === agentId)).toMatchObject({ roleLabel: "Агент", hasCode: false, codeAt: null });

    const got = (await L.access.issueAccessCode(id, "t", agentId)) as { ok: true; code: string };
    expect(got.ok).toBe(true);
    expect((await enter(agentPhone, got.code, "perm")).status).toBe(200);            // агент входит своим постоянным кодом
    const info1 = (await L.access.accessInfo(id)) as { ok: true; staff: { id: number; hasCode: boolean; codeAt: string | null }[] };
    expect(info1.staff.find((x) => x.id === agentId)).toMatchObject({ hasCode: true });
    expect(info1.staff.find((x) => x.id === agentId)!.codeAt).toMatch(/^\d{4}-\d\d-\d\dT/);

    expect(await L.access.issueAccessCode(id, "t", Number(alien!.id))).toEqual({ ok: false, error: "bad_staff" });   // сотрудник другой компании
    expect(await L.access.issueAccessCode(id, "t", Number(nop!.id))).toEqual({ ok: false, error: "no_phone" });
    expect(await L.access.issueAccessCode(id, "t", Number(off!.id))).toEqual({ ok: false, error: "inactive" });
    expect(await L.access.issueAccessCode(id, "t", Number.NaN)).toEqual({ ok: false, error: "bad_staff" });

    expect(await L.access.revokeAccessCode(otherId, agentId, "t")).toEqual({ ok: false, error: "bad_staff" });   // чужую компанию не трогаем
    expect(await L.access.revokeAccessCode(id, agentId, "t")).toEqual({ ok: true, had: true });
    expect((await enter(agentPhone, got.code, "perm")).status).toBe(401);            // код больше не подходит
    expect(await L.access.revokeAccessCode(id, agentId, "t")).toEqual({ ok: true, had: false });   // повторный отзыв — не ошибка
    const [log] = await pg`select count(*)::int as n from admin_audit_log where action in ('partner.code', 'partner.code_revoke') and partner_id = ${id}`;
    expect(Number(log!.n)).toBe(3);                                                  // выдача + два отзыва записаны
  });
});
