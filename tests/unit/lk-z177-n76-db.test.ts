import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z177-n76 (владелец, TG 680/681/682: «бот присылает херню, заставляет снова делиться номером; код надо копировать, и ссылку, чтобы вернуться в ЛК и войти»).
// На НАСТОЯЩЕЙ Postgres, Телеграм подменён (`fetch` к api.telegram.org пишет сообщения). Что держим:
//  1) знакомому (запись в `lk_tg_contacts` по чату) бот НИКОГДА не показывает «Поделиться номером»: /start = сразу код + кнопка-ссылка; второй чат того же номера не стирает первый;
//     один человек с двумя номерами в одном чате получает код по тому номеру, где есть доступ; повторный /start через несколько секунд — новый код, а не «ждите»;
//  2) сообщение: HTML, `<code>123456</code>` копируется по касанию, «Действует 10 минут. Никому не сообщайте.», кнопка url «Войти в кабинет» / «Войти в Админ»; без «Готово»/«Вы подключены»;
//  3) ссылка входа: случайный токен (не код) лежит в базе только хешем, срок кода, одна на код; страница по GET токен НЕ гасит; гасит только POST; код и ссылка гасят друг друга;
//     чужой, просроченный, использованный токен — одна нейтральная страница; счёт неудач и закрытие — как у кода; журнал admin.login с kind=link;
//  4) адрес ссылки — из настройки (APP_URL), на стенде без APP_URL кнопки нет (прод-адрес не подставляется).
// Гоняется только при TEST_DATABASE_URL. Коды и токены в тексты и логи не пишутся: сравниваются в памяти теста.

const DB_URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const P = "n76-";
const PHONE_PREFIX = "7997";   // все телефоны теста — 7997XXXXXXX, чистим по нему
const STEND = "https://stend.test:8443";

type Lib = {
  login: typeof import("@/app/api/lk/login/route");
  verify: typeof import("@/app/api/lk/login/verify/route");
  link: typeof import("@/app/api/lk/login/link/route");
  linkPage: typeof import("@/app/lk/vhod/t/[token]/page");
  webhook: typeof import("@/app/api/lk/tg/webhook/route");
  adminEnter: typeof import("@/app/admin/enter/route");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;

type Btn = { text: string; url?: string };
type Sent = { chat_id: number; text: string; parse_mode?: string; reply_markup?: { remove_keyboard?: boolean; keyboard?: unknown; inline_keyboard?: Btn[][] } };
const sent: Sent[] = [];
const realFetch = globalThis.fetch;

let ipSeq = 0;
const ip = () => `198.76.${1 + Math.floor(ipSeq / 250) % 250}.${1 + (ipSeq++ % 250)}`;
let seq = 0;
const newPhone = (): string => `${PHONE_PREFIX}${String(Date.now() % 10_000).padStart(4, "0")}${String(seq++).padStart(3, "0")}`;
let chatSeq = 760_000;
const newChat = () => ++chatSeq;

const tgUpdate = (body: unknown) =>
  L.webhook.POST(new Request("https://x.test/api/lk/tg/webhook", { method: "POST", headers: { "content-type": "application/json", "x-telegram-bot-api-secret-token": "whsec" }, body: JSON.stringify(body) }));
const share = (phone: string, chat: number, userId: number = chat) =>
  tgUpdate({ message: { chat: { id: chat, type: "private" }, from: { id: chat }, contact: { phone_number: `+${phone}`, user_id: userId } } });
const start = (chat: number, text = "/start") => tgUpdate({ message: { chat: { id: chat, type: "private" }, from: { id: chat }, text } });
const post = (route: { POST: (r: Request) => Promise<Response> }, url: string, body: unknown, addr = ip()) =>
  route.POST(new Request(url, { method: "POST", headers: { "content-type": "application/json", "x-forwarded-for": addr }, body: JSON.stringify(body) }));
const enter = (phone: unknown, code: unknown, kind = "tg", addr = ip()) => post(L.verify, "https://x.test/api/lk/login/verify", { phone, code, kind }, addr);
const adminEnter = (phone: unknown, code: unknown, kind = "tg", addr = ip()) => post(L.adminEnter, "https://x.test/admin/enter", { action: "verify", phone, code, kind }, addr);
/** Нажатие «Войти» на странице ссылки: форма отправляет токен POST-ом в адресе (?t=, как LinkEnter.tsx); how="body" — прежний вид, токен в теле. */
const followLink = (token: string, addr = ip(), how: "query" | "body" = "query") =>
  how === "body"
    ? L.link.POST(new Request("https://x.test/api/lk/login/link", { method: "POST", headers: { "content-type": "application/x-www-form-urlencoded", "x-forwarded-for": addr }, body: new URLSearchParams({ token }) }))
    : L.link.POST(new Request(`https://x.test/api/lk/login/link?t=${encodeURIComponent(token)}`, { method: "POST", headers: { "content-type": "application/x-www-form-urlencoded", "x-forwarded-for": addr }, body: new URLSearchParams() }));

const CODE_MSG = /Код для входа[^:\n]*: <code>(\d{6})<\/code>/;
const botTo = (chat: number) => sent.filter((x) => x.chat_id === chat);
const codeMsgs = (chat: number) => botTo(chat).filter((x) => CODE_MSG.test(x.text));
const lastCode = (chat: number): string => {
  const c = CODE_MSG.exec(codeMsgs(chat).at(-1)?.text ?? "")?.[1];
  if (!c) throw new Error("нет кода для чата " + chat);
  return c;
};
const lastLink = (chat: number): { token: string; url: string; label: string } => {
  const b = codeMsgs(chat).at(-1)?.reply_markup?.inline_keyboard?.[0]?.[0];
  if (!b?.url) throw new Error("нет кнопки-ссылки для чата " + chat);
  return { token: b.url.split("/").at(-1)!, url: b.url, label: b.text };
};
/** Страница ссылки — серверный компонент без обращений к базе; React в окружении теста не глобальный, поэтому подставляем createElement. */
const openPage = (token: string) => (vi.stubGlobal("React", { createElement: () => null }), L.linkPage.default({ params: Promise.resolve({ token }) }));
const pathOf = (r: Response): string => new URL(r.headers.get("location")!, "https://x.test").pathname;
const age = (s = 193) => pg`update lk_login_codes set created_at = now() - make_interval(secs => ${s}) where staff_id in (select id from partner_staff where partner_id like ${P + "%"})`;
const ageAdmin = (s = 61) => pg`update admin_login_codes set created_at = now() - make_interval(secs => ${s}) where who like 'a:%'`;

async function partner(id: string, phone: string) {
  await pg`insert into partners (id, name, mode, phone, stopped) values (${id}, ${"Сайт " + id + " n76x"}, 'live', ${phone}, false)`;
  await pg`insert into partner_staff (partner_id, phone, role) values (${id}, ${phone}, 'admin')`;
  return (await pg`select id::int as id from partner_staff where phone = ${phone}`)[0]!.id as number;
}
const liveCodes = async (sid: number) => Number((await pg`select count(*)::int as n from lk_login_codes where staff_id = ${sid} and used_at is null and expires_at > now()`)[0]!.n);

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

describe.skipIf(!DB_URL)("Z177-n76: вход через бота — код копируется + кнопка-ссылка (real postgres)", () => {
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
      login: await import("@/app/api/lk/login/route"),
      verify: await import("@/app/api/lk/login/verify/route"),
      link: await import("@/app/api/lk/login/link/route"),
      linkPage: await import("@/app/lk/vhod/t/[token]/page"),
      webhook: await import("@/app/api/lk/tg/webhook/route"),
      adminEnter: await import("@/app/admin/enter/route"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from rate_limits where key like 'lk-login:%' or key like 'lk-verify:%' or key like 'admin-enter:%' or key like 'admin-verify:%' or key like 'lk-link:%' or key like 'lk-code:%'`;
    await pg`delete from lk_login_fails where who like 'p:%' or who like 'q:%' or who like 'a:%' or who like 't:%' or who in (select 's:' || id from partner_staff where partner_id like ${P + "%"})`;
    await pg`delete from lk_login_codes where staff_id in (select id from partner_staff where partner_id like ${P + "%"})`;
    await pg`delete from admin_login_codes where who like 'a:%'`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from admin_audit_log where partner_id like ${P + "%"} or action in ('admin.login', 'admin.login.flood')`;
    await pg`delete from partners where id like ${P + "%"}`;
    await pg`delete from lk_tg_contacts where phone like ${PHONE_PREFIX + "%"}`;
    sent.length = 0;
  };
  beforeEach(async () => {
    await clean();
    bot(true);
    process.env.APP_URL = STEND;
    delete process.env.ADMIN_PHONES;
    delete process.env.ADMIN_CODES;
    delete process.env.LK_TG_OUTBOX;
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
    delete process.env.APP_URL;
    delete process.env.ADMIN_PHONES;
    delete process.env.ADMIN_CODES;
    delete process.env.LK_TG_OUTBOX;
  });
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  // ---------- 1. знакомому — сразу код + кнопка ----------
  it("знакомый чат: /start = ОДНО сообщение — код в <code>, срок и «никому», кнопка-ссылка «Войти в кабинет»; без «Готово» и «Вы подключены», без «Поделиться»", async () => {
    const phone = newPhone();
    const chat = newChat();
    await partner(P + "a", phone);
    await share(phone, chat);
    sent.length = 0;
    await age(11);
    await start(chat);
    expect(botTo(chat)).toHaveLength(1);
    const m = botTo(chat)[0]!;
    expect(m.parse_mode).toBe("HTML");
    expect(m.text).toMatch(/^Код для входа: <code>\d{6}<\/code>\nДействует 10 минут\. Никому не сообщайте\.$/);
    expect(m.text).not.toMatch(/Готово|Вы подключены|Поделиться/);
    expect(m.reply_markup?.keyboard).toBeUndefined();
    const b = m.reply_markup?.inline_keyboard;
    expect(b).toHaveLength(2);                                  // Z3489: под кнопкой-ссылкой — отдельной строкой «Скопировать код» (`tests/unit/lk-login-copy-button.test.ts`)
    expect(b![0]).toHaveLength(1);
    expect(b![1]).toHaveLength(1);
    expect(b![1]![0]!.text).toBe("📋 Скопировать код");
    expect(b![0]![0]!.text).toBe("Войти в кабинет");
    expect(b![0]![0]!.url).toMatch(new RegExp(`^${STEND}/lk/vhod/t/[A-Za-z0-9_-]{32,}$`));
  });

  it("первый раз: «Поделиться номером» один раз; после контакта — «Номер подключён» (клавиатура убрана) и отдельным сообщением код + кнопка; дальше /start номер не просит никогда", async () => {
    const phone = newPhone();
    const chat = newChat();
    await partner(P + "b", phone);
    await start(chat);
    expect(botTo(chat)).toHaveLength(1);
    expect(JSON.stringify(botTo(chat)[0]!.reply_markup)).toContain("request_contact");
    sent.length = 0;
    await share(phone, chat);
    expect(botTo(chat)).toHaveLength(2);
    expect(botTo(chat)[0]!.text).toBe("Номер подключён.");
    expect(botTo(chat)[0]!.reply_markup).toEqual({ remove_keyboard: true });
    expect(CODE_MSG.test(botTo(chat)[1]!.text)).toBe(true);
    expect(botTo(chat)[1]!.reply_markup?.inline_keyboard?.[0]?.[0]?.text).toBe("Войти в кабинет");
    for (let i = 0; i < 3; i++) {
      await age(12);
      await start(chat, i === 1 ? "/start lk" : "/start");   // глубокая ссылка с сайта: параметр ничего не меняет
    }
    expect(JSON.stringify(sent.slice(2))).not.toContain("request_contact");
    expect(codeMsgs(chat)).toHaveLength(4);
  });

  it("сотрудник админа: кнопка «Войти в Админ», код входа в «Админ»", async () => {
    const phone = newPhone();
    const chat = newChat();
    process.env.ADMIN_PHONES = phone;
    await share(phone, chat);
    sent.length = 0;
    await age();
    await ageAdmin();
    await start(chat);
    const m = botTo(chat).at(-1)!;
    expect(m.text).toMatch(/^Код для входа в «Админ»: <code>\d{6}<\/code>\nДействует 10 минут\. Никому не сообщайте\.$/);
    expect(m.reply_markup?.inline_keyboard?.[0]?.[0]?.text).toBe("Войти в Админ");
    expect((await adminEnter(phone, lastCode(chat))).status).toBe(200);
  });

  it("повторный /start через 10+ секунд — новый код; раньше — короткое «код выше», без «нажмите на сайте»", async () => {
    const phone = newPhone();
    const chat = newChat();
    const sid = await partner(P + "c", phone);
    await share(phone, chat);
    sent.length = 0;
    await start(chat);
    expect(codeMsgs(chat)).toHaveLength(0);
    expect(botTo(chat)).toHaveLength(1);
    expect(botTo(chat)[0]!.text).toMatch(/выше/);
    expect(botTo(chat)[0]!.text).not.toMatch(/\d{6}/);
    expect(botTo(chat)[0]!.text).toMatch(/^Код придёт сюда/);   // нейтрально: по тексту не видно, есть ли сотрудник
    await age(11);
    await start(chat);
    expect(codeMsgs(chat)).toHaveLength(1);
    expect(await liveCodes(sid)).toBe(2);
  });

  // ---------- 2. причины «снова просит номер» ----------
  it("второй чат того же номера НЕ стирает первый: оба знакомы, номер не просят ни тот, ни другой; код уходит в тот чат, где человек сейчас", async () => {
    const phone = newPhone();
    const a = newChat();
    const b = newChat();
    await partner(P + "d", phone);
    await share(phone, a);
    await age();
    await share(phone, b);
    sent.length = 0;
    await age();
    await start(a);
    expect(JSON.stringify(botTo(a))).not.toContain("request_contact");
    expect(codeMsgs(a)).toHaveLength(1);   // код ушёл туда, откуда пришёл /start, а не в последний привязанный чат
    expect(codeMsgs(b)).toHaveLength(0);
    await age();
    await start(b);
    expect(JSON.stringify(botTo(b))).not.toContain("request_contact");
    expect(codeMsgs(b)).toHaveLength(1);
    expect((await pg`select count(*)::int as n from lk_tg_contacts where phone = ${phone}`)[0]!.n).toBe(2);
  });

  it("кнопка сайта после /start из чата A шлёт код в A (последний живой чат), а не в чужой старый", async () => {
    const phone = newPhone();
    const a = newChat();
    const b = newChat();
    await partner(P + "e", phone);
    await share(phone, a);
    await age();
    await share(phone, b);
    await age();
    await start(a);
    sent.length = 0;
    await age();
    expect((await post(L.login, "https://x.test/api/lk/login", { phone })).status).toBe(200);
    expect(codeMsgs(a)).toHaveLength(1);
    expect(codeMsgs(b)).toHaveLength(0);
  });

  it("один человек — два номера в одном чате: код приходит по номеру, где есть доступ, даже если последним делились номером без доступа", async () => {
    const work = newPhone();
    const other = newPhone();
    const chat = newChat();
    await partner(P + "f", work);
    await share(work, chat);
    await share(other, chat);   // номер без сотрудника: запомнили, но кода нет
    sent.length = 0;
    await age();
    await start(chat);
    expect(JSON.stringify(botTo(chat))).not.toContain("request_contact");
    expect(codeMsgs(chat)).toHaveLength(1);
    expect((await enter(work, lastCode(chat))).status).toBe(200);
  });

  it("номер без доступа: нейтральное «номер запомнили» без цифр и без «такого номера нет»; кнопки-ссылки нет", async () => {
    const phone = newPhone();
    const chat = newChat();
    await share(phone, chat);
    expect(botTo(chat)).toHaveLength(2);
    expect(botTo(chat)[0]).toMatchObject({ text: "Номер подключён.", reply_markup: { remove_keyboard: true } });   // клавиатура «Поделиться» убрана
    const m = botTo(chat)[1]!;
    expect(m.text).not.toMatch(/\d{6}|нет такого|не найден/i);
    expect(m.reply_markup).toBeUndefined();
  });

  // ---------- 3. ссылка входа ----------
  it("ссылка: токен — не код, в базе только хеш; срок = срок кода; страница по GET токен не гасит; POST входит (cookie, переход в кабинет, markLogin); повтор — нейтральная страница", async () => {
    const phone = newPhone();
    const chat = newChat();
    const sid = await partner(P + "g", phone);
    await share(phone, chat);
    const { token } = lastLink(chat);
    const code = lastCode(chat);
    expect(token).not.toContain(code);
    const [row] = await pg`select link_hash, extract(epoch from expires_at - created_at)::float as ttl, used_at from lk_login_codes where staff_id = ${sid}`;
    expect(row!.link_hash).toMatch(/^[0-9a-f]{64}$/);
    expect(row!.link_hash).not.toBe(token);
    expect(JSON.stringify(row)).not.toContain(token);
    expect(Math.round(row!.ttl)).toBe(600);
    // предпросмотр ссылки Телеграмом и антивирус: сколько угодно GET страницы — токен жив
    // Chrome при Referrer-Policy no-referrer шлёт форме Origin: null — вход по ссылке тогда всегда «устарела» (кадры на сборке 29.12): страница держит same-origin
    expect((await import("@/app/lk/vhod/t/[token]/page")).metadata.referrer).toBe("same-origin");
    for (let i = 0; i < 3; i++) await openPage(token);
    expect((await pg`select used_at from lk_login_codes where staff_id = ${sid}`)[0]!.used_at).toBeNull();
    const ok = await followLink(token);
    expect(ok.status).toBe(303);
    expect(pathOf(ok)).toBe("/lk/limit");
    expect(ok.headers.get("set-cookie")).toMatch(/^lk_partner=/);
    expect((await pg`select used_at from lk_login_codes where staff_id = ${sid}`)[0]!.used_at).not.toBeNull();
    expect((await pg`select last_login_at from partner_staff where id = ${sid}`)[0]!.last_login_at).not.toBeNull();
    const again = await followLink(token);
    expect(again.status).toBe(303);
    expect(pathOf(again)).toBe("/lk/vhod/ustarela");
    // текст страницы: один на все причины (по нему не видно, какая), но объясняет и «только что вошли» (вердикт d1 29.12 20:51)
    const stale = await fs.readFile(path.join(process.cwd(), "app/lk/vhod/ustarela/page.tsx"), "utf8");
    expect(stale).toContain("Эта ссылка уже использована или устарела");
    expect(stale).toContain("Если вы уже вошли — кнопка откроет кабинет");
    expect(stale).toContain("бот пришлёт новую ссылку");
    expect(stale).not.toContain("новой вкладке");
    expect(stale).toContain('href="/admin/vhod"');   // вторая кнопка: вход для администратора (страница есть: app/admin/vhod)
    expect(again.headers.get("set-cookie")).toBeNull();
    expect((await enter(phone, code)).status).toBe(401);   // код той же записи погашен вместе со ссылкой
  });

  it("код гасит ссылку: ввели код на сайте — ссылка из того же сообщения больше не входит", async () => {
    const phone = newPhone();
    const chat = newChat();
    await partner(P + "h", phone);
    await share(phone, chat);
    expect((await enter(phone, lastCode(chat))).status).toBe(200);
    const r = await followLink(lastLink(chat).token);
    expect(pathOf(r)).toBe("/lk/vhod/ustarela");
    expect(r.headers.get("set-cookie")).toBeNull();
  });

  it("новый код вытесняет старые сверх трёх живых — вместе с их ссылками; просроченная ссылка не входит", async () => {
    const phone = newPhone();
    const chat = newChat();
    const sid = await partner(P + "i", phone);
    await share(phone, chat);
    const first = lastLink(chat).token;
    for (let i = 0; i < 3; i++) {
      await age();
      await start(chat);
    }
    expect(await liveCodes(sid)).toBe(3);
    expect(pathOf((await followLink(first)))).toBe("/lk/vhod/ustarela");
    const last = lastLink(chat).token;
    await pg`update lk_login_codes set expires_at = now() - interval '1 second' where staff_id = ${sid}`;
    expect(pathOf((await followLink(last)))).toBe("/lk/vhod/ustarela");
  });

  it("чужой, пустой и мусорный токен — одна нейтральная страница; неудачи считаются по адресу, на шестой и верная ссылка с этого адреса не входит", async () => {
    const phone = newPhone();
    const chat = newChat();
    await partner(P + "j", phone);
    await share(phone, chat);
    const { token } = lastLink(chat);
    const bad = ip();
    for (const t of ["", "x", "A".repeat(43), "../../etc", "A".repeat(500)]) {
      const r = await followLink(t, bad);
      expect(r.status).toBe(303);
      expect(pathOf(r)).toBe("/lk/vhod/ustarela");
    }
    const locked = await followLink(token, bad);
    expect(pathOf(locked)).toBe("/lk/vhod/ustarela");   // как у кода: закрыто этому адресу, ответ тот же
    expect(locked.headers.get("set-cookie")).toBeNull();
    const fine = await followLink(token, ip());   // другой адрес не закрыт
    expect(pathOf(fine)).toBe("/lk/limit");
  });

  it("сотрудник, закрытый за суточный потолок, по ссылке не входит; ссылка остаётся неиспользованной", async () => {
    const phone = newPhone();
    const chat = newChat();
    const sid = await partner(P + "k", phone);
    await share(phone, chat);
    await pg`insert into lk_login_fails (who, ip_hash, kind, fails, locked_until) values (${"s:" + sid}, '*', 'day', 0, now() + interval '30 minutes')`;
    const r = await followLink(lastLink(chat).token);
    expect(pathOf(r)).toBe("/lk/vhod/ustarela");
    expect(r.headers.get("set-cookie")).toBeNull();
    expect((await pg`select used_at from lk_login_codes where staff_id = ${sid}`)[0]!.used_at).toBeNull();
  });

  it("администратор: ссылка → cookie «Админ», переход в «Партнёры», в журнале admin.login с kind=link (номер замаскирован); повтор — нейтрально; код той же записи погашен", async () => {
    const phone = newPhone();
    const chat = newChat();
    process.env.ADMIN_PHONES = phone;
    await share(phone, chat);
    const { token, label } = lastLink(chat);
    expect(label).toBe("Войти в Админ");
    const code = lastCode(chat);
    const [row] = await pg`select link_hash from admin_login_codes where who like 'a:%'`;
    expect(row!.link_hash).toMatch(/^[0-9a-f]{64}$/);
    await openPage(token);
    expect((await pg`select used_at from admin_login_codes where who like 'a:%'`)[0]!.used_at).toBeNull();
    const ok = await followLink(token, undefined, "body");
    expect(ok.status).toBe(303);
    expect(pathOf(ok)).toBe("/admin/partners");
    expect(ok.headers.get("set-cookie")).toMatch(/^lk_admin=/);
    const log = await pg`select detail, actor from admin_audit_log where action = 'admin.login' order by id desc limit 1`;
    expect(log[0]!.detail).toMatchObject({ kind: "link" });
    expect(JSON.stringify(log[0])).not.toContain(phone);
    expect(pathOf((await followLink(token)))).toBe("/lk/vhod/ustarela");
    expect((await adminEnter(phone, code)).status).toBe(401);
  });

  it("токен из кабинета не подходит как код и наоборот: ввод токена в поле кода — обычная ошибка со счётом", async () => {
    const phone = newPhone();
    const chat = newChat();
    await partner(P + "l", phone);
    await share(phone, chat);
    expect((await enter(phone, lastLink(chat).token)).status).toBe(401);
  });

  // ---------- 4. адрес ссылки ----------
  it("стенд без APP_URL (есть исходящий файл — закрытый стенд): кнопки-ссылки нет, прод-адрес не подставляется; код есть", async () => {
    delete process.env.APP_URL;
    process.env.LK_TG_OUTBOX = "/nonexistent/n76-outbox.jsonl";
    const mod = await import("@/lib/lk/tg-bot");
    expect(mod.lkLinkBase()).toBeNull();
    process.env.APP_URL = STEND;
    expect(mod.lkLinkBase()).toBe(STEND);
    delete process.env.LK_TG_OUTBOX;
    delete process.env.APP_URL;
    expect(mod.lkLinkBase()).toBe("https://rem-lab.online");   // прод: адрес по умолчанию, как у ссылок наружу
    process.env.LK_LINK_BASE = "https://x.example/";
    expect(mod.lkLinkBase()).toBe("https://x.example");
    delete process.env.LK_LINK_BASE;
  });

  it("закрытый стенд без APP_URL: сообщение с кодом и словами «Введите его на сайте», без inline-кнопки — прод-адрес не подставляется", async () => {
    delete process.env.APP_URL;
    process.env.LK_TG_OUTBOX = "/nonexistent/n76-outbox.jsonl";
    const phone = newPhone();
    const chat = newChat();
    await partner(P + "m", phone);
    const out: Sent[] = [];
    const send = async (chat_id: number, text: string, reply_markup?: Sent["reply_markup"], o?: { html?: boolean }) => (out.push({ chat_id, text, reply_markup, ...(o?.html ? { parse_mode: "HTML" } : {}) }), true);
    const { handleLkUpdate } = await import("@/lib/lk/tg-bot");
    await handleLkUpdate({ message: { chat: { id: chat, type: "private" }, from: { id: chat }, contact: { phone_number: "+" + phone, user_id: chat } } }, send);
    const m = out.find((x) => CODE_MSG.test(x.text))!;
    expect(m.text).toContain("Введите его на сайте");
    expect(m.reply_markup?.inline_keyboard).toBeUndefined();
    expect(JSON.stringify(out)).not.toContain("rem-lab.online");
  });

  it("Telegram не принял кнопку-ссылку (внутренний адрес стенда): тот же код уходит вторым запросом без кнопки, а ссылка — строкой текста", async () => {
    delete process.env.LK_TG_OUTBOX;
    process.env.LK_TG_TOKEN = "t-n76";
    const bodies: Array<Record<string, unknown>> = [];
    const fetchMock = vi.fn(async (_u: unknown, init?: { body?: string }) => {
      bodies.push(JSON.parse(init!.body!));
      return new Response(JSON.stringify({ ok: bodies.length > 1 }));
    });
    vi.stubGlobal("fetch", fetchMock);
    const { lkTgSender } = await import("@/lib/lk/tg-bot");
    const ok = await lkTgSender()!(5, "Код для входа: <code>123456</code>", { inline_keyboard: [[{ text: "Войти в кабинет", url: "https://192.168.0.44:8443/lk/vhod/t/x" }]] }, { html: true });
    vi.unstubAllGlobals();
    delete process.env.LK_TG_TOKEN;
    expect(ok).toBe(true);
    expect(bodies).toHaveLength(2);
    expect(bodies[0]!.reply_markup).toBeDefined();
    expect(bodies[1]!.reply_markup).toBeUndefined();
    expect(String(bodies[1]!.text)).toContain("<code>123456</code>");
    expect(String(bodies[1]!.text)).toContain("Ссылка для входа: https://192.168.0.44:8443/lk/vhod/t/x");
    expect(bodies[1]!.parse_mode).toBe("HTML");
  });
});
