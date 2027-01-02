import { promises as fs, readFileSync } from "node:fs";
import path from "node:path";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { loginScreenSource, loginStepSource } from "./_lk-login-source";

// Z177-n53 (владелец, TG 399/485): вход через бота кабинета и ОДНО поле кода — на НАСТОЯЩЕЙ Postgres, Телеграм подменён (`fetch` к api.telegram.org пишет сообщения).
//  1) свой контакт в боте → сразу код входа (тот же путь, что у кнопки на сайте); чужой контакт — отказ; неизвестный номер — «Номер запомнили» без кода;
//  2) /start подключённого чата не просит номер снова; 3) тексты бота — точные названия кнопок сайта;
//  4) поле кода на любом шаге принимает любой годный код (из бота или постоянный); ошибка пишется ОДИН раз, по заявленному виду; ответы не выдают, какой вид подошёл.
// Гоняется только при TEST_DATABASE_URL, иначе пропускается. Коды входа (6 цифр) в тексты и логи не пишутся: сравниваются в памяти теста.

const URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const P = "n53-";
const PHONE_PREFIX = "7998";   // все телефоны теста — 7998XXXXXXX, чистим по нему

type Lib = {
  login: typeof import("@/app/api/lk/login/route");
  verify: typeof import("@/app/api/lk/login/verify/route");
  webhook: typeof import("@/app/api/lk/tg/webhook/route");
  adminEnter: typeof import("@/app/admin/enter/route");
  access: typeof import("@/lib/admin/login-access");
  lc: typeof import("@/lib/lk/login-code");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;

type Sent = { chat_id: number; text: string; parse_mode?: string; reply_markup?: { remove_keyboard?: boolean; keyboard?: unknown; inline_keyboard?: Array<Array<{ text: string; url?: string }>> } };
const sent: Sent[] = [];
const realFetch = globalThis.fetch;

let ipSeq = 0;
const ip = () => `198.53.${1 + Math.floor(ipSeq / 250) % 250}.${1 + (ipSeq++ % 250)}`;
let seq = 0;
const newPhone = (): string => `${PHONE_PREFIX}${String(Date.now() % 10_000).padStart(4, "0")}${String(seq++).padStart(3, "0")}`;
let chatSeq = 900_000;
const newChat = () => ++chatSeq;

const post = (route: { POST: (r: Request) => Promise<Response> }, url: string, body: unknown, addr = ip()) =>
  route.POST(new Request(url, { method: "POST", headers: { "content-type": "application/json", "x-forwarded-for": addr }, body: JSON.stringify(body) }));
const ask = (phone: unknown, addr = ip()) => post(L.login, "https://x.test/api/lk/login", { phone }, addr);
const enter = (phone: unknown, code: unknown, kind: string, addr = ip()) => post(L.verify, "https://x.test/api/lk/login/verify", { phone, code, kind }, addr);
const adminAsk = (phone: unknown, addr = ip()) => post(L.adminEnter, "https://x.test/admin/enter", { action: "request", phone }, addr);
const adminEnter = (phone: unknown, code: unknown, kind: string, addr = ip()) => post(L.adminEnter, "https://x.test/admin/enter", { action: "verify", phone, code, kind }, addr);
const tgUpdate = (body: unknown) =>
  L.webhook.POST(new Request("https://x.test/api/lk/tg/webhook", { method: "POST", headers: { "content-type": "application/json", "x-telegram-bot-api-secret-token": "whsec" }, body: JSON.stringify(body) }));
/** Человек делится номером: свой контакт (`user_id` = он сам) или чужой. */
const share = (phone: string, chat: number, userId: number = chat) =>
  tgUpdate({ message: { chat: { id: chat, type: "private" }, from: { id: chat }, contact: { phone_number: `+${phone}`, user_id: userId } } });
const start = (chat: number) => tgUpdate({ message: { chat: { id: chat, type: "private" }, from: { id: chat }, text: "/start" } });

const CODE_MSG = /Код для входа[^:\n]*: <code>(\d{6})<\/code>/;
/** Сообщения бота этому чату, в которых есть код входа. */
const codeMsgs = (chat: number) => sent.filter((x) => x.chat_id === chat && CODE_MSG.test(x.text));
const lastCode = (chat: number): string => {
  const c = CODE_MSG.exec(codeMsgs(chat).at(-1)?.text ?? "")?.[1];
  if (!c) throw new Error("нет кода для чата " + chat);
  return c;
};
const botTo = (chat: number) => sent.filter((x) => x.chat_id === chat);
const wrongOf = (right: string) => (right === "000000" ? "111111" : "000000");
const age = () => pg`update lk_login_codes set created_at = now() - interval '61 seconds' where staff_id in (select id from partner_staff where partner_id like ${P + "%"})`;

async function partner(id: string, phone: string) {
  await pg`insert into partners (id, name, mode, phone, stopped) values (${id}, ${"Сайт " + id + " n53x"}, 'live', ${phone}, false)`;
  // строку администратора заводим сами (в жизни её создаёт первый вход или «Добавить» в «Партнёрах»)
  await pg`insert into partner_staff (partner_id, phone, role) values (${id}, ${phone}, 'admin')`;
  return (await pg`select id::int as id from partner_staff where phone = ${phone}`)[0]!.id as number;
}
const liveCodes = async (sid: number) => Number((await pg`select count(*)::int as n from lk_login_codes where staff_id = ${sid} and used_at is null and expires_at > now()`)[0]!.n);
const allCodes = async (sid: number) => Number((await pg`select count(*)::int as n from lk_login_codes where staff_id = ${sid}`)[0]!.n);
const failRows = async (who: string) => await pg`select kind, fails from lk_login_fails where who = ${who} order by kind`;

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

describe.skipIf(!URL)("Z177-n53: вход через бота и одно поле кода (real postgres)", () => {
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
      adminEnter: await import("@/app/admin/enter/route"),
      access: await import("@/lib/admin/login-access"),
      lc: await import("@/lib/lk/login-code"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from rate_limits where key like 'lk-login:%' or key like 'lk-verify:%' or key like 'admin-enter:%' or key like 'admin-verify:%'`;
    await pg`delete from lk_login_fails where who like 'p:%' or who like 'q:%' or who like 'a:%' or who in (select 's:' || id from partner_staff where partner_id like ${P + "%"})`;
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
    delete process.env.ADMIN_PHONES;
    delete process.env.ADMIN_CODES;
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

  // ---------- 1. свой контакт → сразу код ----------
  it("свой контакт + сотрудник с доступом: ровно ОДИН код сразу, текст с точным названием кнопки сайта, кнопка «Поделиться» убрана; код входит один раз", async () => {
    const phone = newPhone();
    const chat = newChat();
    const sid = (await partner(P + "a", phone))!;
    await share(phone, chat);
    expect(codeMsgs(chat)).toHaveLength(1);
    expect(botTo(chat)).toHaveLength(2);   // «Номер подключён.» (кнопка «Поделиться» убрана) и код — без «Готово»
    expect(botTo(chat)[0]).toMatchObject({ text: "Номер подключён.", reply_markup: { remove_keyboard: true } });
    const m = codeMsgs(chat)[0]!;
    expect(m.parse_mode).toBe("HTML");
    expect(m.text).toMatch(/^Код для входа: <code>\d{6}<\/code>\nДействует 10 минут\. Никому не сообщайте\./);
    expect(m.reply_markup?.inline_keyboard?.[0]?.[0]?.text).toBe("Войти в кабинет");
    expect(await allCodes(sid)).toBe(1);
    const [row] = await pg`select code_hash, extract(epoch from expires_at - created_at)::float as ttl from lk_login_codes where staff_id = ${sid}`;
    expect(row!.code_hash).toMatch(/^[0-9a-f]{64}$/);
    expect(Math.round(row!.ttl)).toBe(600);
    const code = lastCode(chat);
    expect((await enter(phone, code, "tg")).status).toBe(200);
    expect((await enter(phone, code, "tg")).status).toBe(401);   // разовый
  });

  it("повтор контакта в пределах TG_RESEND_SEC: нового кода нет, в ответе цифр нет; через минуту — новый", async () => {
    const phone = newPhone();
    const chat = newChat();
    const sid = (await partner(P + "b", phone))!;
    await share(phone, chat);
    await share(phone, chat);
    await share(phone, chat);
    expect(await allCodes(sid)).toBe(1);
    expect(codeMsgs(chat)).toHaveLength(1);
    const replies = botTo(chat).slice(2).filter((r) => r.text !== "Номер подключён.");
    expect(replies).toHaveLength(2);
    for (const r of replies) {
      expect(r.text).not.toMatch(/\d{6}/);
      expect(r.text).toMatch(/^Код придёт сюда/);
      expect(r.text).toContain("«Получить код в Телеграме»");
    }
    await age();
    await share(phone, chat);
    expect(await allCodes(sid)).toBe(2);
    expect(codeMsgs(chat)).toHaveLength(2);
  });

  it("контакт другого человека (user_id не совпал) — отказ: номер не запоминается, кода нет", async () => {
    const phone = newPhone();
    const chat = newChat();
    const sid = (await partner(P + "c", phone))!;
    await share(phone, chat, chat + 1);   // чужой контакт: user_id ≠ отправитель
    expect(await allCodes(sid)).toBe(0);
    expect(await pg`select 1 from lk_tg_contacts where phone = ${phone}`).toHaveLength(0);
    expect(botTo(chat)).toHaveLength(1);
    expect(botTo(chat)[0]!.text).toContain("Поделитесь своим номером");
    expect(botTo(chat)[0]!.text).not.toMatch(/\d{6}/);
  });

  it("неизвестный номер: номер запомнили, кода нет, ответ тот же, что у закрытого входа и у «код только что слали» — по тексту не видно, есть ли сотрудник", async () => {
    const ghostChat = newChat();
    await share(newPhone(), ghostChat);   // телефона нет ни у партнёров, ни у сотрудников
    expect(await pg`select count(*)::int as n from lk_login_codes`).toEqual([{ n: 0 }]);
    const ghost = botTo(ghostChat);
    expect(ghost).toHaveLength(2);
    expect(ghost[0]).toMatchObject({ text: "Номер подключён.", reply_markup: { remove_keyboard: true } });
    expect(ghost[1]!.text).toMatch(/^Код придёт сюда/);
    expect(ghost[1]!.text).not.toMatch(/нет такого|не найден|неизвестн|\d{6}/i);
    expect(ghost[1]!.reply_markup).toBeUndefined();

    const lockedPhone = newPhone();
    const lockedChat = newChat();
    const lsid = (await partner(P + "d", lockedPhone))!;
    await pg`insert into lk_login_fails (who, ip_hash, kind, fails, locked_until) values (${"s:" + lsid}, '*', 'day', 0, now() + interval '1 hour')`;
    await share(lockedPhone, lockedChat);
    expect(await allCodes(lsid)).toBe(0);
    expect(botTo(lockedChat).map((x) => x.text)).toEqual(ghost.map((x) => x.text));

    const recentPhone = newPhone();
    const recentChat = newChat();
    await partner(P + "e", recentPhone);
    await share(recentPhone, recentChat);
    await share(recentPhone, recentChat);
    expect(botTo(recentChat)[3]!.text).toBe(ghost[1]!.text);
  });

  it("неподключённый к сайту номер администратора/без бота у сайта: ответ сайта «sent» всем одинаково (защита не ослаблена)", async () => {
    const known = newPhone();
    await partner(P + "f", known);
    const a = await (await ask(known)).json();   // бот этого человека не открыт
    const b = await (await ask(newPhone())).json();
    expect(a).toEqual({ state: "sent" });
    expect(b).toEqual(a);
  });

  it("кнопка на сайте и бот делят один счёт: код с сайта → контакт в ту же минуту нового кода не даёт; и наоборот (одновременно — тоже один)", async () => {
    const phone = newPhone();
    const chat = newChat();
    const sid = (await partner(P + "g", phone))!;
    // бот открыт раньше, чем нажали на сайте: сайт выпускает код, контакт после него — нет
    await pg`insert into lk_tg_contacts (phone, chat_id) values (${phone}, ${chat})`;
    expect(await (await ask(phone)).json()).toEqual({ state: "sent" });
    expect(await allCodes(sid)).toBe(1);
    await share(phone, chat);
    expect(await allCodes(sid)).toBe(1);

    // одновременно: сайт и бот в один миг — одна строка
    const phone2 = newPhone();
    const chat2 = newChat();
    const sid2 = (await partner(P + "h", phone2))!;
    await pg`insert into lk_tg_contacts (phone, chat_id) values (${phone2}, ${chat2})`;
    await Promise.all([ask(phone2), share(phone2, chat2), start(chat2), ask(phone2)]);
    expect(await allCodes(sid2)).toBe(1);
    expect(sent.filter((x) => x.chat_id === chat2 && CODE_MSG.test(x.text))).toHaveLength(1);   // победил сайт или бот — по тексту любой, но сообщение одно
  });

  it("живых кодов не больше TG_LIVE_CODES, как бы часто (раз в минуту) ни присылали контакт и /start", async () => {
    const phone = newPhone();
    const chat = newChat();
    const sid = (await partner(P + "i", phone))!;
    for (let i = 0; i < 6; i++) {
      await age();
      await (i % 2 === 0 ? share(phone, chat) : start(chat));
      expect(await liveCodes(sid)).toBeLessThanOrEqual(L.lc.TG_LIVE_CODES);
    }
    expect(await liveCodes(sid)).toBe(L.lc.TG_LIVE_CODES);
    expect(await allCodes(sid)).toBe(6);
  });

  // ---------- 2. /start ----------
  it("/start подключённого чата: номер не просим, выдаём код по привязанному номеру; повторный /start сразу — без кода, «Вы подключены»", async () => {
    const phone = newPhone();
    const chat = newChat();
    const sid = (await partner(P + "j", phone))!;
    await pg`insert into lk_tg_contacts (phone, chat_id) values (${phone}, ${chat})`;   // человек подключился раньше
    await start(chat);
    const first = botTo(chat);
    expect(first).toHaveLength(1);
    expect(first[0]!.text).toMatch(/^Код для входа: <code>\d{6}<\/code>\n/);
    expect(JSON.stringify(first[0]!.reply_markup ?? {})).not.toContain("request_contact");
    expect(first[0]!.text).not.toContain("Поделиться номером");
    expect(await allCodes(sid)).toBe(1);
    await start(chat);
    const second = botTo(chat)[1]!;
    expect(second.text).toMatch(/^Код придёт сюда/);
    expect(second.text).toContain("«Получить код в Телеграме»");
    expect(second.text).not.toMatch(/\d{6}/);
    expect(JSON.stringify(second.reply_markup ?? {})).not.toContain("request_contact");
    expect(await allCodes(sid)).toBe(1);
    expect((await enter(phone, lastCode(chat), "tg")).status).toBe(200);
  });

  it("/start нового чата просит номер кнопкой; подключённый, но без сотрудника — «Вы подключены» без кода", async () => {
    const chat = newChat();
    await start(chat);
    expect(botTo(chat)).toHaveLength(1);
    expect(JSON.stringify(botTo(chat)[0]!.reply_markup)).toContain("request_contact");
    const ghostChat = newChat();
    await share(newPhone(), ghostChat);
    await start(ghostChat);
    const last = botTo(ghostChat).at(-1)!;
    expect(last.text).toMatch(/^Код придёт сюда/);
    expect(last.text).not.toMatch(/\d{6}/);
    expect(JSON.stringify(last.reply_markup ?? {})).not.toContain("request_contact");
  });

  // ---------- 3. тексты ----------
  it("тексты бота называют кнопки сайта точно: каждая «…» кнопка из бота есть в LoginForm; старого «Получить код» без «в Телеграме» нет", () => {
    const bot = readFileSync("lib/lk/tg-bot.ts", "utf8");
    const form = loginScreenSource();   // Z4044: кнопки — в общих шагах входа
    expect(bot).not.toMatch(/Вернитесь на сайт и нажмите/);
    expect(bot).not.toMatch(/«Получить код»/);
    expect(bot).toContain("«Получить код в Телеграме»");
    expect(form).toContain("Получить код в Телеграме");
    expect(form).toContain("Отправить код ещё раз");
  });

  it("экран входа: «Войти постоянным кодом» есть на шагах «телефон», «код», «бот»; подпись поля на шаге кода — «Код из Телеграма или постоянный код»", () => {
    // Z4044: шаги — отдельные файлы `components/lk/login/*`; кнопка стоит на своей строке, не внутри условия «бот выключен»
    const code = loginStepSource("code");
    const perm = (s: string) => s.split("\n").find((l) => /\{(PHONE|CODE|BOT)_STEP_TEXT\.perm(anent)?\}<\/Button>/.test(l)) ?? "";
    for (const [name, src] of [["код", code], ["бот", loginStepSource("bot")], ["телефон", loginStepSource("phone")]] as const) {
      const line = perm(src);
      expect(line, `шаг «${name}»: кнопки «Войти постоянным кодом» нет`).toMatch(/^\s*<Button /);
      expect(line, `шаг «${name}»: кнопка не спрятана условием`).not.toMatch(/botOff|isHidden|hidden|&&/);
      expect(src, `шаг «${name}»`).toMatch(/perm(anent)?: "Войти постоянным кодом"/);
    }
    expect(code).toContain('field: "Код из Телеграма или постоянный код"');
  });

  // ---------- 4. одно поле кода: кабинет ----------
  it("кабинет: постоянный код в поле «из Телеграма» входит; код из бота в поле «постоянный» входит и гасится; постоянный не гасится", async () => {
    const phone = newPhone();
    const chat = newChat();
    await partner(P + "k", phone);
    const perm = ((await L.access.issueAccessCode(P + "k", "t")) as { code: string }).code;
    expect((await enter(phone, perm, "tg")).status).toBe(200);
    expect((await enter(phone, perm, "tg")).status).toBe(200);   // не погашен
    expect((await enter(phone, perm, "perm")).status).toBe(200);
    await share(phone, chat);
    const tg = lastCode(chat);
    expect((await enter(phone, tg, "perm")).status).toBe(200);
    expect((await enter(phone, tg, "perm")).status).toBe(401);   // погашен
    expect((await enter(phone, tg, "tg")).status).toBe(401);
    expect((await enter(phone, perm, "perm")).status).toBe(200);   // постоянный всё ещё жив
  });

  it("кабинет: неверный код в любом поле — ОДНА ошибка в счёте по заявленному виду, пять подряд — закрыто; строк в lk_login_fails не больше прежнего", async () => {
    const A = "198.53.250.1";
    for (const kind of ["tg", "perm"]) {
      await clean();
      const p2 = newPhone();
      const sid2 = (await partner(P + "l2", p2))!;
      const code2 = ((await L.access.issueAccessCode(P + "l2", "t")) as { code: string }).code;
      const bad = wrongOf(code2);
      expect((await enter(p2, bad, kind, A)).status).toBe(401);
      expect(await failRows("s:" + sid2)).toEqual([{ kind, fails: 1 }, { kind: "day", fails: 1 }].sort((x, y) => x.kind.localeCompare(y.kind)));   // одна на пару и одна суточная — как и было
      for (let i = 0; i < 3; i++) expect((await enter(p2, bad, kind, A)).status).toBe(401);
      const fifth = await enter(p2, bad, kind, A);
      expect(fifth.status).toBe(429);
      expect(await fifth.json()).toEqual({ error: "locked" });
      expect((await enter(p2, code2, kind, A)).status).toBe(429);   // даже верный из этого же поля — закрыто
      const rows = await failRows("s:" + sid2);
      expect(rows.length).toBeLessThanOrEqual(2);
      expect(rows.find((r) => r.kind === kind)!.fails).toBe(5);
    }
  });

  it("кабинет: верный код из ДРУГОГО вида не пишет ошибку и сбрасывает счёт заявленного вида; верный вход после трёх ошибок обнуляет пару", async () => {
    const phone = newPhone();
    const sid = (await partner(P + "m", phone))!;
    const perm = ((await L.access.issueAccessCode(P + "m", "t")) as { code: string }).code;
    const A = "198.53.250.2";
    for (let i = 0; i < 3; i++) expect((await enter(phone, wrongOf(perm), "tg", A)).status).toBe(401);
    expect(await failRows("s:" + sid)).toEqual([{ kind: "day", fails: 3 }, { kind: "tg", fails: 3 }]);
    expect((await enter(phone, perm, "tg", A)).status).toBe(200);   // постоянный в поле «из бота»
    expect(await failRows("s:" + sid)).toEqual([{ kind: "day", fails: 3 }]);   // пара обнулена, ошибок не добавлено
  });

  it("кабинет: чужой телефон отвечает и считается как настоящий, в любом поле (метки p:/s: не расходятся по ответам)", async () => {
    const real = newPhone();
    const ghost = newPhone();
    await partner(P + "n", real);
    const perm = ((await L.access.issueAccessCode(P + "n", "t")) as { code: string }).code;
    const bad = wrongOf(perm);
    const trace = async (phone: string, addr: string, kind: string) => {
      const out: Array<{ status: number; body: unknown }> = [];
      for (let i = 0; i < 6; i++) {
        const r = await enter(phone, bad, kind, addr);
        out.push({ status: r.status, body: await r.json() });
      }
      return out;
    };
    for (const kind of ["tg", "perm"]) {
      const a = await trace(real, `198.53.251.${kind === "tg" ? 1 : 2}`, kind);
      const b = await trace(ghost, `198.53.251.${kind === "tg" ? 3 : 4}`, kind);
      expect(b).toEqual(a);
      expect(a.map((x) => x.status)).toEqual([401, 401, 401, 401, 429, 429]);
    }
    expect((await enter(ghost, perm, "tg")).status).toBe(401);   // постоянный код чужого номера никого не пускает
    expect((await enter(ghost, perm, "perm")).status).toBe(401);
  });

  it("кабинет: строки счёта у несуществующего телефона — по одной на заявленный вид (без суточной), у настоящего — пара и суточная; ничего сверх прежнего", async () => {
    const real = newPhone();
    const ghost = newPhone();
    const sid = (await partner(P + "o", real))!;
    for (const [phone, addr] of [[real, "198.53.253.1"], [ghost, "198.53.253.2"]] as const) {
      for (let i = 0; i < 3; i++) expect((await enter(phone, "123456", "tg", addr)).status).toBe(401);
    }
    expect(await failRows("s:" + sid)).toEqual([{ kind: "day", fails: 3 }, { kind: "tg", fails: 3 }]);
    expect(await pg`select kind, fails from lk_login_fails where who like 'p:%' order by kind`).toEqual([{ kind: "tg", fails: 3 }]);
  });

  // ---------- 4б. одно поле кода: «Админ» ----------
  it("«Админ»: постоянный код в поле «из бота» входит, код бота в поле «постоянный» входит и гасится; неверный — одна ошибка по заявленному виду (метка a:)", async () => {
    const phone = newPhone();
    const chat = newChat();
    process.env.ADMIN_PHONES = phone;
    process.env.ADMIN_CODES = `${phone}:123456`;
    await pg`insert into lk_tg_contacts (phone, chat_id) values (${phone}, ${chat})`;
    expect((await adminEnter(phone, "123456", "tg")).status).toBe(200);
    expect((await adminEnter(phone, "123456", "tg")).status).toBe(200);   // постоянный не гасится
    expect(await (await adminAsk(phone)).json()).toEqual({ state: "sent" });
    const mine = sent.filter((x) => x.chat_id === chat).at(-1)!;
    const botCode = /<code>(\d{6})<\/code>/.exec(mine.text)![1]!;
    expect((await adminEnter(phone, botCode, "perm")).status).toBe(200);
    expect((await adminEnter(phone, botCode, "perm")).status).toBe(401);   // погашен
    const A = "198.53.250.9";
    const snap = async () => Object.fromEntries((await pg`select kind, fails::int as fails from lk_login_fails where who like 'a:%'`).map((r) => [r.kind as string, r.fails as number]));
    const before = await snap();
    expect((await adminEnter(phone, "654321", "tg", A)).status).toBe(401);
    const after = await snap();
    expect((after.tg ?? 0) - (before.tg ?? 0)).toBe(1);        // одна ошибка — по заявленному виду «tg»
    expect((after.perm ?? 0) - (before.perm ?? 0)).toBe(0);    // по другому виду ошибки нет
    expect((after.day ?? 0) - (before.day ?? 0)).toBe(1);      // и одна суточная
    for (let i = 0; i < 3; i++) expect((await adminEnter(phone, "654321", "tg", A)).status).toBe(401);
    expect((await adminEnter(phone, "654321", "tg", A)).status).toBe(429);
    expect((await adminEnter(phone, "123456", "tg", A)).status).toBe(429);   // закрыто и для верного
  });

  it("«Админ»: чужой телефон отвечает и считается как администратор (метки q:/a:), в любом поле", async () => {
    const adm = newPhone();
    const stranger = newPhone();
    process.env.ADMIN_PHONES = adm;
    process.env.ADMIN_CODES = `${adm}:123456`;
    const trace = async (phone: string, addr: string, kind: string) => {
      const out: Array<{ status: number; body: unknown }> = [];
      for (let i = 0; i < 6; i++) {
        const r = await adminEnter(phone, "654321", kind, addr);
        out.push({ status: r.status, body: await r.json() });
      }
      return out;
    };
    for (const kind of ["tg", "perm"]) {
      const a = await trace(adm, `198.53.252.${kind === "tg" ? 1 : 2}`, kind);
      const b = await trace(stranger, `198.53.252.${kind === "tg" ? 3 : 4}`, kind);
      expect(b).toEqual(a);
      expect(a.map((x) => x.status)).toEqual([401, 401, 401, 401, 429, 429]);
    }
    expect((await adminEnter(stranger, "123456", "tg")).status).toBe(401);
  });

  it("вход партнёра по номеру администратора: постоянный код в поле «из бота» ведёт в «Админ»", async () => {
    const phone = newPhone();
    process.env.ADMIN_PHONES = phone;
    process.env.ADMIN_CODES = `${phone}:123456`;
    const r = await enter(phone, "123456", "tg");
    expect(r.status).toBe(200);
    expect(await r.json()).toEqual({ ok: true, next: "/admin/partners" });
  });

  // ---------- 5. администратор: код входа в «Админ» сразу после контакта и /start (приёмка c2) ----------
  const ADMIN_MSG = /Код для входа в «Админ»: <code>(\d{6})<\/code>/;
  const adminCodeMsgs = (chat: number) => sent.filter((x) => x.chat_id === chat && ADMIN_MSG.test(x.text));
  const adminCodeOf = (chat: number): string => ADMIN_MSG.exec(adminCodeMsgs(chat).at(-1)?.text ?? "")![1]!;
  const adminCodes = async () => Number((await pg`select count(*)::int as n from admin_login_codes where who like 'a:%'`)[0]!.n);
  const staffCodes = async () => Number((await pg`select count(*)::int as n from lk_login_codes`)[0]!.n);
  const ageAdmin = () => pg`update admin_login_codes set created_at = now() - interval '61 seconds' where who like 'a:%'`;
  const NEUTRAL = /^Код придёт сюда/;

  it("админ: свой контакт → ровно ОДИН код входа в «Админ», текст по заданию, кнопка убрана; код входит; сотруднику кабинета кода нет", async () => {
    const phone = newPhone();
    const chat = newChat();
    process.env.ADMIN_PHONES = phone;
    await share(phone, chat);
    expect(await adminCodes()).toBe(1);
    expect(await staffCodes()).toBe(0);
    expect(botTo(chat)).toHaveLength(2);   // «Номер подключён.» и код
    expect(botTo(chat)[0]).toMatchObject({ text: "Номер подключён.", reply_markup: { remove_keyboard: true } });
    const m = adminCodeMsgs(chat)[0]!;
    expect(m.text).toMatch(/^Код для входа в «Админ»: <code>\d{6}<\/code>\nДействует 10 минут\. Никому не сообщайте\./);
    expect(m.reply_markup?.inline_keyboard?.[0]?.[0]?.text).toBe("Войти в Админ");
    const [row] = await pg`select code_hash, who, extract(epoch from expires_at - created_at)::float as ttl from admin_login_codes where who like 'a:%'`;
    expect(row!.code_hash).toMatch(/^[0-9a-f]{64}$/);
    expect(Math.round(row!.ttl)).toBe(600);
    const code = adminCodeOf(chat);
    expect((await adminEnter(phone, code, "tg")).status).toBe(200);
    expect((await adminEnter(phone, code, "tg")).status).toBe(401);   // разовый
  });

  it("админ: повтор контакта в TG_RESEND_SEC — нового кода нет, ответ нейтральный и тот же, что у неизвестного номера; через минуту — новый", async () => {
    const phone = newPhone();
    const chat = newChat();
    process.env.ADMIN_PHONES = phone;
    await share(phone, chat);
    await share(phone, chat);
    await share(phone, chat);
    expect(await adminCodes()).toBe(1);
    const repl = botTo(chat).slice(2).filter((r) => r.text !== "Номер подключён.");
    expect(repl).toHaveLength(2);
    const ghostChat = newChat();
    await share(newPhone(), ghostChat);   // не админ и не сотрудник
    for (const r of repl) {
      expect(r.text).toMatch(NEUTRAL);
      expect(r.text).not.toMatch(/\d{6}/);
      expect(r).toEqual({ ...botTo(ghostChat)[1]!, chat_id: chat });   // по тексту не видно, администратор ли номер
    }
    await ageAdmin();
    await share(phone, chat);
    expect(await adminCodes()).toBe(2);
    expect(adminCodeMsgs(chat)).toHaveLength(2);
  });

  it("админ: /start подключённого чата — без запроса номера, код входа в «Админ»; повторный /start сразу — «Вы подключены» без кода", async () => {
    const phone = newPhone();
    const chat = newChat();
    process.env.ADMIN_PHONES = phone;
    await pg`insert into lk_tg_contacts (phone, chat_id) values (${phone}, ${chat})`;
    await start(chat);
    const first = botTo(chat);
    expect(first).toHaveLength(1);
    expect(first[0]!.text).toMatch(/^Код для входа в «Админ»: <code>\d{6}<\/code>\n/);
    expect(JSON.stringify(first[0]!.reply_markup ?? {})).not.toContain("request_contact");
    expect(await adminCodes()).toBe(1);
    await start(chat);
    const second = botTo(chat)[1]!;
    expect(second.text).toMatch(/^Код придёт сюда/);
    expect(second.text).not.toMatch(/\d{6}/);
    expect(await adminCodes()).toBe(1);
    const ghostChat = newChat();
    await share(newPhone(), ghostChat);
    await start(ghostChat);
    expect(second).toEqual({ ...botTo(ghostChat).at(-1)!, chat_id: chat });   // «Вы подключены» — тот же текст у обычного подключённого
    expect((await adminEnter(phone, adminCodeOf(chat), "tg")).status).toBe(200);
  });

  it("админ: чужой контакт (user_id не совпал) — ничего: номер не запомнен, кода нет", async () => {
    const phone = newPhone();
    const chat = newChat();
    process.env.ADMIN_PHONES = phone;
    await share(phone, chat, chat + 1);
    expect(await adminCodes()).toBe(0);
    expect(await pg`select 1 from lk_tg_contacts where phone = ${phone}`).toHaveLength(0);
    expect(botTo(chat)[0]!.text).toContain("Поделитесь своим номером");
  });

  it("админ закрыт (суточный потолок) или бот без ключа — нейтральный ответ, кода нет", async () => {
    const phone = newPhone();
    const chat = newChat();
    process.env.ADMIN_PHONES = phone;
    const who = `a:${(await import("@/lib/login/engine")).tag("admin-phone", phone)}`;
    await pg`insert into lk_login_fails (who, ip_hash, kind, fails, locked_until) values (${who}, '*', 'day', 0, now() + interval '1 hour')`;
    await share(phone, chat);
    expect(await adminCodes()).toBe(0);
    expect(botTo(chat)).toHaveLength(2);
    expect(botTo(chat)[1]!.text).toMatch(NEUTRAL);
  });

  it("номер и админ, и сотрудник партнёра: ОДИН код — админский (как в /api/lk/login/verify, где админский вход приоритетнее); кнопка на сайте и бот делят счёт", async () => {
    const phone = newPhone();
    const chat = newChat();
    process.env.ADMIN_PHONES = phone;
    await partner(P + "z", phone);
    await share(phone, chat);
    expect(await adminCodes()).toBe(1);
    expect(await staffCodes()).toBe(0);
    expect(botTo(chat)).toHaveLength(2);
    const code = adminCodeOf(chat);
    const r = await enter(phone, code, "tg");   // вход партнёра по номеру администратора → «Админ»
    expect(r.status).toBe(200);
    expect(await r.json()).toEqual({ ok: true, next: "/admin/partners" });
    // сайт «Админ» и бот в один миг — один код
    const p2 = newPhone();
    const c2 = newChat();
    process.env.ADMIN_PHONES = p2;
    await pg`insert into lk_tg_contacts (phone, chat_id) values (${p2}, ${c2})`;
    await Promise.all([adminAsk(p2), share(p2, c2), start(c2), adminAsk(p2)]);
    expect(await adminCodes()).toBe(2);   // первый (phone) + один у p2
    expect(sent.filter((x) => x.chat_id === c2 && CODE_MSG.test(x.text))).toHaveLength(1);
  });

  it("не-админ — как раньше: сотрудник получает код кабинета (не «Админ»), живых кодов администратора нет; сайт «Админ» отвечает «sent» всем", async () => {
    const phone = newPhone();
    const chat = newChat();
    process.env.ADMIN_PHONES = newPhone();   // админ — другой человек
    await partner(P + "y", phone);
    await share(phone, chat);
    expect(await staffCodes()).toBe(1);
    expect(await adminCodes()).toBe(0);
    expect(codeMsgs(chat)).toHaveLength(1);
    expect(codeMsgs(chat)[0]!.text).not.toContain("«Админ»");
    expect(await (await adminAsk(phone)).json()).toEqual({ state: "sent" });
  });

  it("журнал «Админ»: у admin.login пишется фактический вид (какой код подошёл) и заявленный; ответ сайта одинаков", async () => {
    const phone = newPhone();
    process.env.ADMIN_PHONES = phone;
    process.env.ADMIN_CODES = `${phone}:123456`;
    const a = await adminEnter(phone, "123456", "tg");   // постоянный в поле «из бота»
    expect(a.status).toBe(200);
    const [log] = await pg`select detail from admin_audit_log where action = 'admin.login' order by id desc limit 1`;
    expect(log!.detail).toMatchObject({ kind: "perm", declared: "tg" });
    expect(JSON.stringify(log!.detail)).not.toContain(phone);
  });
});
