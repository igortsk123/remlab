import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z3423 (вход как в sup2, шаг 5, сервер): кнопка сайта «Получить код в Телеграме» — код не чаще раза в 192 с (3:12) и не больше 3 запросов за 10 минут на один вход;
// дальше — ответ `rate_limit` (HTTP 429), код не уходит. Что держим (слово директора 01.01: своя константа в файлах кабинета, «Админ» — прежние 60 с; телефон неизвестен — счёт и ответ те же):
//   1) 1-й запрос — код ушёл; 191 с — нового кода нет; 192 с — новый; 3-й запрос засчитан; 4-й за 10 минут — `rate_limit`, кода нет, в ответе «через сколько»;
//   2) отказанный запрос счётчик не растит; окно скользящее: через 10 минут после первых запросов снова можно;
//   3) неизвестный телефон и настоящий отвечают ОДИНАКОВО (те же «sent» ×3 и «rate_limit» на 4-м), в счётчике телефона нет, разный формат номера — один счёт;
//   4) бот (`issueTgCode` со своим промежутком) не затронут: счётчик сайта не растит, его запрос сайт не «съедает», промежуток 10 с работает при активном 192 с;
//   5) «Админ» не затронут: свой код админу по-прежнему раз в 60 с; номер администратора в счёте сайта — как любой другой (по 429 его не отличить);
//   6) нет бота на сервере («no_bot») запросы не считает; `TG_RESEND_SEC` остался 60, 192 — отдельная константа `LK_RESEND_SEC`.
// На НАСТОЯЩЕЙ Postgres (пустая БД, схема из db/init/*.sql), гоняется только при TEST_DATABASE_URL; Телеграм подменён. Время — по базе: возраст кодов и запросов сдвигаем в таблицах.

const URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const P = "lkrs-";
const PHONE_PREFIX = "7995";

type Lib = {
  login: typeof import("@/app/api/lk/login/route");
  code: typeof import("@/lib/lk/login-code");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;

type Sent = { chat_id: number; text: string };
const sent: Sent[] = [];
const realFetch = globalThis.fetch;

let ipSeq = 0;
const ip = () => `198.61.${1 + Math.floor(ipSeq / 250) % 250}.${1 + (ipSeq++ % 250)}`;   // у каждого запроса свой адрес: счётчики адреса не мешают
let seq = 0;
let seqFlip = 0;
const newPhone = (): string => `${PHONE_PREFIX}${String(Date.now() % 10_000).padStart(4, "0")}${String(seq++).padStart(3, "0")}`;
const pretty = (p: string) => `+${p[0]} ${p.slice(1, 4)} ${p.slice(4, 7)}-${p.slice(7, 9)}-${p.slice(9)}`;
const ask = (phone: unknown, addr = ip()) =>
  L.login.POST(new Request("https://x.test/api/lk/login", { method: "POST", headers: { "content-type": "application/json", "x-forwarded-for": addr }, body: JSON.stringify({ phone }) }));
let chatSeq = 960_000;
const newChat = () => ++chatSeq;
const connect = (phone: string, chat: number) => pg`insert into lk_tg_contacts (phone, chat_id) values (${phone}, ${chat}) on conflict (phone, chat_id) do update set created_at = now()`;
const codesTo = (chat: number) => sent.filter((x) => x.chat_id === chat && /<code>\d{6}<\/code>/.test(x.text));

async function staff(id: string, phone: string): Promise<number> {
  await pg`insert into partners (id, name, mode, phone, stopped) values (${id}, ${"Сайт " + id}, 'live', ${phone}, false)`;
  await pg`insert into partner_staff (partner_id, phone, role, active) values (${id}, ${phone}, 'admin', true)`;
  return (await pg`select id::int as id from partner_staff where phone = ${phone}`)[0]!.id as number;
}
/** Сдвинуть в прошлое коды сотрудника (промежуток между кодами считается по `created_at`). */
const ageCodes = (sid: number, secs: number) => pg`update lk_login_codes set created_at = now() - make_interval(secs => ${secs}) where staff_id = ${sid}`;
/** Сдвинуть в прошлое счёт запросов по ключу «кто» (окно 10 минут — по `window_start`). */
const ageRequests = (who: string, secs: number) => pg`update rate_limits set window_start = window_start - make_interval(secs => ${secs}) where key = ${"lk-code:" + who}`;   // каждую запись на столько же назад (ключ таблицы — ключ + начало окна, совпасть им нельзя)
const counted = async (who: string): Promise<number> => Number((await pg`select coalesce(sum(count), 0)::int as n from rate_limits where key = ${"lk-code:" + who}`)[0]!.n);

describe.skipIf(!URL)("Z3423: кнопка сайта — код раз в 192 с и не больше 3 запросов за 10 минут (real postgres)", () => {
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
    L = { login: await import("@/app/api/lk/login/route"), code: await import("@/lib/lk/login-code") };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from rate_limits where key like 'lk-login:%' or key like 'lk-code:%'`;
    await pg`delete from lk_login_fails`;
    await pg`delete from admin_login_codes`;
    await pg`delete from lk_login_codes where staff_id in (select id from partner_staff where partner_id like ${P + "%"})`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from admin_audit_log where partner_id like ${P + "%"} or action like 'admin.login%'`;
    await pg`delete from partners where id like ${P + "%"}`;
    await pg`delete from lk_tg_contacts where phone like ${PHONE_PREFIX + "%"}`;
    sent.length = 0;
  };
  beforeEach(async () => {
    await clean();
    process.env.LK_TG_TOKEN = "123:TEST";
    delete process.env.ADMIN_PHONES;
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
    delete process.env.LK_TG_TOKEN;
    delete process.env.ADMIN_PHONES;
  });
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("константы: сайт 192 с (3:12), бот и «Админ» — прежние; окно 10 минут, 3 запроса", () => {
    expect(L.code.LK_RESEND_SEC).toBe(192);
    expect(L.code.TG_RESEND_SEC).toBe(60);   // его берут «Админ» и код по умолчанию — не менять
    expect(L.code.LK_CODE_REQ_MAX).toBe(3);
    expect(L.code.LK_CODE_REQ_WINDOW_SEC).toBe(600);
  });

  it("1-й, 3-й и 4-й запрос; 191 с — кода нет, 192 с — есть; 4-й за 10 минут — rate_limit (429), кода нет", async () => {
    const phone = newPhone();
    const chat = newChat();
    const sid = await staff(P + "a", phone);
    await connect(phone, chat);
    const r1 = await ask(phone);
    expect(r1.status).toBe(200);
    expect(await r1.json()).toEqual({ state: "sent" });
    expect(codesTo(chat)).toHaveLength(1);                       // 1-й запрос: код ушёл
    await ageCodes(sid, 191);
    expect((await ask(phone)).status).toBe(200);                 // 2-й: через 191 с — промежуток не вышел, нового кода нет, ответ тот же
    expect(codesTo(chat)).toHaveLength(1);
    await ageCodes(sid, 192);
    expect((await ask(phone)).status).toBe(200);                 // 3-й: через 192 с — новый код
    expect(codesTo(chat)).toHaveLength(2);
    await ageCodes(sid, 192);                                    // промежуток вышел, но это уже 4-й запрос за 10 минут
    await ageRequests("s:" + sid, 100);                          // первые запросы были 100 с назад → место освободится примерно через 500 с
    const r4 = await ask(phone);
    expect(r4.status).toBe(429);
    const body = (await r4.json()) as { error: string; retryAfterSec: number };
    expect(body.error).toBe("rate");
    expect(body.retryAfterSec).toBeGreaterThanOrEqual(495);
    expect(body.retryAfterSec).toBeLessThanOrEqual(501);
    expect(r4.headers.get("retry-after")).toBe(String(body.retryAfterSec));
    expect(codesTo(chat)).toHaveLength(2);                       // кода нет
  });

  it("отказанный запрос счётчик не растит; окно скользящее: через 10 минут после первых запросов можно снова", async () => {
    const phone = newPhone();
    const chat = newChat();
    const sid = await staff(P + "b", phone);
    await connect(phone, chat);
    for (let i = 0; i < 3; i++) expect((await ask(phone)).status).toBe(200);
    expect(await counted("s:" + sid)).toBe(3);
    expect((await ask(phone)).status).toBe(429);
    expect((await ask(phone)).status).toBe(429);
    expect(await counted("s:" + sid)).toBe(3);                   // отказы не считаются — долбёжка не продлевает закрытие
    await ageRequests("s:" + sid, 601);                          // все три запроса старше 10 минут
    await ageCodes(sid, 601);
    const r = await ask(phone);
    expect(r.status).toBe(200);
    expect(codesTo(chat)).toHaveLength(2);                       // после окна — новый код
    expect(await counted("s:" + sid)).toBe(1);                   // старые записи окна убраны
  });

  it("неизвестный телефон: тот же счёт и те же ответы, что у настоящего; в счётчике телефона нет; разный формат номера — один счёт", async () => {
    const real = newPhone();
    const unknown = newPhone();
    const chat = newChat();
    await staff(P + "c", real);
    await connect(real, chat);
    const seqOf = async (phone: string, fmt: (p: string) => string) => {
      const out: Array<[number, string | undefined]> = [];
      for (let i = 0; i < 4; i++) {
        const r = await ask(fmt(phone));
        const b = (await r.json()) as { state?: string; error?: string };
        out.push([r.status, b.state ?? b.error]);
      }
      return out;
    };
    const a = await seqOf(real, (p) => p);
    const b = await seqOf(unknown, (p) => (seqFlip++ % 2 ? pretty(p) : p));          // формат номера меняется между запросами
    expect(a).toEqual([[200, "sent"], [200, "sent"], [200, "sent"], [429, "rate"]]);
    expect(b).toEqual(a);                                                              // по ответам не видно, есть ли такой сотрудник
    const keys = (await pg`select key from rate_limits where key like 'lk-code:%'`).map((x) => x.key as string);
    expect(keys.some((k) => k.startsWith("lk-code:p:"))).toBe(true);
    expect(keys.every((k) => !k.includes(unknown) && !k.includes(real))).toBe(true);    // номера в ключах нет
    expect(sent.filter((x) => /<code>\d{6}<\/code>/.test(x.text))).toHaveLength(1);      // всего один код — настоящему; выдуманному телефону никто ничего не отправил
  });

  it("бот не затронут: его запрос сайт не считает и не съедает, свой промежуток 10 с работает при активных 192 с", async () => {
    const phone = newPhone();
    const chat = newChat();
    const sid = await staff(P + "d", phone);
    await connect(phone, chat);
    const viaBot = () => L.code.issueTgCode(phone, async (c, t) => { sent.push({ chat_id: c, text: t }); return true; }, "tg-bot", (code) => `<code>${code}</code>`, undefined, { resendSec: 10 });
    expect(await viaBot()).toBe("issued");
    expect(await counted("s:" + sid)).toBe(0);                  // бот запросы сайта не считает
    await ageCodes(sid, 11);
    expect(await viaBot()).toBe("issued");                       // 11 с после прошлого кода: бот ждёт 10 с, а не 192 с
    await ageCodes(sid, 11);
    expect((await ask(phone)).status).toBe(200);                 // сайт: 11 с < 192 с — кода нет, но запрос засчитан
    expect(codesTo(chat)).toHaveLength(2);
    expect(await counted("s:" + sid)).toBe(1);
    for (let i = 0; i < 2; i++) await ask(phone);
    expect((await ask(phone)).status).toBe(429);                 // сайт закрыт на 10 минут…
    await ageCodes(sid, 11);
    expect(await viaBot()).toBe("issued");                       // …а бот по-прежнему выдаёт код человеку, нажавшему /start
  });

  it("«Админ» не затронут: код админу раз в 60 с, как и было; номер администратора в счёте сайта — как любой другой", async () => {
    const phone = newPhone();
    const chat = newChat();
    process.env.ADMIN_PHONES = phone;
    await connect(phone, chat);
    const adminCodes = () => sent.filter((x) => x.chat_id === chat && /Код для входа в «Админ»/.test(x.text));
    expect((await ask(phone)).status).toBe(200);
    expect(adminCodes()).toHaveLength(1);
    await pg`update admin_login_codes set created_at = now() - interval '61 seconds'`;
    expect((await ask(phone)).status).toBe(200);
    expect(adminCodes()).toHaveLength(2);                        // у админа промежуток прежний — 60 с, не 192
    await pg`update admin_login_codes set created_at = now() - interval '61 seconds'`;
    expect((await ask(phone)).status).toBe(200);
    expect(adminCodes()).toHaveLength(3);
    await pg`update admin_login_codes set created_at = now() - interval '61 seconds'`;
    expect((await ask(phone)).status).toBe(429);                 // 4-й запрос с сайта — как у любого номера; по ответу админ не виден
    expect(adminCodes()).toHaveLength(3);
  });

  it("без бота на сервере (no_bot) запросы не считаются", async () => {
    const phone = newPhone();
    const sid = await staff(P + "e", phone);
    for (let i = 0; i < 6; i++) expect(await L.code.requestTgCode(phone, null, ip())).toBe("no_bot");
    expect(await counted("s:" + sid)).toBe(0);
    expect((await pg`select 1 from rate_limits where key like 'lk-code:%'`).length).toBe(0);
  });

  it("два одновременных запроса не пробивают потолок: из четырёх разом засчитано не больше трёх", async () => {
    const phone = newPhone();
    const sid = await staff(P + "f", phone);
    const res = await Promise.all([1, 2, 3, 4].map(() => L.code.takeCodeRequest("s:" + sid)));
    expect(res.filter((r) => r.ok)).toHaveLength(3);
    expect(await counted("s:" + sid)).toBe(3);
  });
});
