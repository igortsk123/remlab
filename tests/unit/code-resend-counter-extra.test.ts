import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z4463 (доделка к Z3423, ДОСТУП): счётчик запросов кода с сайта — не больше 3 за 10 минут на один вход (`takeCodeRequest`, `rate_limits`, ключ `lk-code:<кто>`).
// Приёмка p24 нашла три поломки, которых основной тест `lk-login-code-resend.test.ts` не видел. Здесь они закрыты (код не менялся — только проверки):
//   W4) «через сколько освободится» считается от ПЕРВОЙ записи окна (самой старой), а не от последней;
//   W6) чистка старых записей стирает только записи СВОЕГО ключа: чужой ключ (другой вход, другой ограничитель) цел, даже если он старше окна;
//   W8) окно чистки и счёта — 10 минут: через 5 и через 9 минут после первых запросов отказ остаётся (старая запись моложе 10 минут не исчезает).
// Плюс защита рядом: запись с двумя запросами в одной секунде считается за два (сумма, а не число строк), чужой вход с полным счётом не закрывает наш.
// На НАСТОЯЩЕЙ Postgres (пустая БД, схема из db/init/*.sql), гоняется только при TEST_DATABASE_URL; Телеграм подменён. Время — по базе: записи сдвигаем в таблице.

const URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const P = "lkrx-";
const PHONE_PREFIX = "7996";
const FOREIGN = "p6z4463-";   // ключи чужих ограничителей в таблице rate_limits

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
const ip = () => `198.62.${1 + Math.floor(ipSeq / 250) % 250}.${1 + (ipSeq++ % 250)}`;   // у каждого запроса свой адрес: счётчики адреса не мешают
let seq = 0;
const newPhone = (): string => `${PHONE_PREFIX}${String(Date.now() % 10_000).padStart(4, "0")}${String(seq++).padStart(3, "0")}`;
const ask = (phone: unknown, addr = ip()) =>
  L.login.POST(new Request("https://x.test/api/lk/login", { method: "POST", headers: { "content-type": "application/json", "x-forwarded-for": addr }, body: JSON.stringify({ phone }) }));
let chatSeq = 970_000;
const newChat = () => ++chatSeq;
const connect = (phone: string, chat: number) => pg`insert into lk_tg_contacts (phone, chat_id) values (${phone}, ${chat}) on conflict (phone, chat_id) do update set created_at = now()`;
const codesTo = (chat: number) => sent.filter((x) => x.chat_id === chat && /<code>\d{6}<\/code>/.test(x.text));

async function staff(id: string, phone: string): Promise<number> {
  await pg`insert into partners (id, name, mode, phone, stopped) values (${id}, ${"Сайт " + id}, 'live', ${phone}, false)`;
  await pg`insert into partner_staff (partner_id, phone, role, active) values (${id}, ${phone}, 'admin', true)`;
  return (await pg`select id::int as id from partner_staff where phone = ${phone}`)[0]!.id as number;
}
/** Положить в счёт запись «count запросов, secs секунд назад» (начало окна — секунда, как пишет сам счётчик). */
const put = (key: string, secsAgo: number, count = 1) =>
  pg`insert into rate_limits (key, window_start, count) values (${key}, date_trunc('second', now()) - make_interval(secs => ${secsAgo}), ${count})`;
/** Сдвинуть в прошлое все записи счёта по ключу «кто». */
const ageRequests = (who: string, secs: number) => pg`update rate_limits set window_start = window_start - make_interval(secs => ${secs}) where key = ${"lk-code:" + who}`;
const counted = async (who: string): Promise<number> => Number((await pg`select coalesce(sum(count), 0)::int as n from rate_limits where key = ${"lk-code:" + who}`)[0]!.n);
const rows = async (like: string) => (await pg`select key, count::int as count from rate_limits where key like ${like} order by key, window_start`).map((r) => `${r.key as string}×${r.count as number}`);

describe.skipIf(!URL)("Z4463: счётчик запросов кода — окно 10 минут, чистка только своего ключа, «через сколько» от первой записи (real postgres)", () => {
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
    await pg`delete from rate_limits where key like 'lk-login:%' or key like 'lk-code:%' or key like ${FOREIGN + "%"}`;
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

  it("через 5 и через 9 минут после первых запросов отказ остаётся (окно — 10 минут), записи не пропадают, «через сколько» — остаток окна", async () => {
    const phone = newPhone();
    const chat = newChat();
    const sid = await staff(P + "a", phone);
    const who = "s:" + sid;
    await connect(phone, chat);
    for (const [age, left] of [[301, 299], [541, 59]] as const) {
      await pg`delete from rate_limits where key = ${"lk-code:" + who}`;
      await pg`delete from lk_login_codes where staff_id = ${sid}`;
      sent.length = 0;
      for (let i = 0; i < 3; i++) expect((await ask(phone)).status, `запрос ${i + 1}`).toBe(200);
      expect(await counted(who)).toBe(3);
      await ageRequests(who, age);                                        // первые три запроса были age секунд назад — окно (600 с) ещё не вышло
      const r = await ask(phone);
      expect(r.status, `через ${age} с`).toBe(429);
      const body = (await r.json()) as { error: string; retryAfterSec: number };
      expect(body.error).toBe("rate");
      expect(body.retryAfterSec, `через ${age} с: остаток окна`).toBeGreaterThanOrEqual(left - 4);
      expect(body.retryAfterSec, `через ${age} с: остаток окна`).toBeLessThanOrEqual(left + 1);
      expect(r.headers.get("retry-after")).toBe(String(body.retryAfterSec));
      expect(await counted(who), `через ${age} с: старые записи целы`).toBe(3);
      expect(codesTo(chat), `через ${age} с: кода нет`).toHaveLength(1);   // новый код не ушёл (1 — от самого первого запроса)
    }
  });

  it("чистка стирает только свой ключ: чужой вход, чужой ограничитель и другой ключ с тем же началом — целы, даже если старше окна", async () => {
    const sid = await staff(P + "b", newPhone());
    const mine = "s:" + sid;
    await put("lk-code:" + mine, 700, 2);                                 // свои записи старше окна — чистка их уберёт
    await put("lk-code:s:999001", 7200, 2);                               // чужой вход, старше окна
    await put("lk-code:s:999001", 30, 3);                                 // чужой вход, полный счёт — закрыт
    await put("lk-login:" + FOREIGN + "x", 7200, 5);                      // другой ограничитель (вход по паролю/адресу), старше окна
    await put(FOREIGN + "other", 7200, 4);                                // совсем чужой ключ
    await put(FOREIGN + "other", 100, 1);
    const before = (await rows("lk-login:" + FOREIGN + "%")).concat(await rows(FOREIGN + "%"), await rows("lk-code:s:999001"));
    expect(before).toHaveLength(5);
    expect(await L.code.takeCodeRequest(mine)).toEqual({ ok: true });      // запрос засчитан, чужой полный счёт нас не закрыл
    expect(await counted(mine), "свои старые записи убраны, новый запрос один").toBe(1);
    const after = (await rows("lk-login:" + FOREIGN + "%")).concat(await rows(FOREIGN + "%"), await rows("lk-code:s:999001"));
    expect(after, "чужие записи не тронуты").toEqual(before);
    const other = await L.code.takeCodeRequest("s:999001");                // у чужого входа свой счёт: закрыт (3 запроса 30 с назад), а старые записи убираются только теперь
    expect(other.ok).toBe(false);
    expect(await counted("s:999001"), "у чужого входа убрана только запись старше окна").toBe(3);
    expect(await counted(mine), "наши записи чужой запрос не трогает").toBe(1);
  });

  it("«через сколько» — от ПЕРВОЙ (самой старой) записи: 400, 200 и 10 секунд назад → ≈200 с; после этого срока место освобождается", async () => {
    const phone = newPhone();
    const sid = await staff(P + "c", phone);
    const who = "s:" + sid;
    await put("lk-code:" + who, 400);
    await put("lk-code:" + who, 200);
    await put("lk-code:" + who, 10);
    const r = await ask(phone);
    expect(r.status).toBe(429);
    const body = (await r.json()) as { error: string; retryAfterSec: number };
    expect(body.retryAfterSec).toBeGreaterThanOrEqual(196);              // от последней записи было бы ≈590, от средней ≈390
    expect(body.retryAfterSec).toBeLessThanOrEqual(201);
    expect(r.headers.get("retry-after")).toBe(String(body.retryAfterSec));
    const direct = await L.code.takeCodeRequest(who);
    expect(direct.ok).toBe(false);
    if (!direct.ok) {
      expect(direct.retryAfterSec).toBeGreaterThanOrEqual(196);
      expect(direct.retryAfterSec).toBeLessThanOrEqual(201);
    }
    expect(await counted(who), "отказанные запросы счётчик не растят").toBe(3);
    await ageRequests(who, body.retryAfterSec + 1);                       // прошёл ровно указанный срок: самая старая запись вышла из окна
    expect(await L.code.takeCodeRequest(who)).toEqual({ ok: true });      // место освободилось, как сказано в ответе
  });

  it("одна запись с двумя запросами в секунду считается за два (сумма, не число строк); срок — от неё же", async () => {
    const phone = newPhone();
    const sid = await staff(P + "d", phone);
    const who = "s:" + sid;
    await put("lk-code:" + who, 500, 2);                                  // два запроса в одну секунду, 500 с назад
    await put("lk-code:" + who, 20, 1);
    expect(await counted(who)).toBe(3);
    const r = await L.code.takeCodeRequest(who);
    expect(r.ok, "2 + 1 = 3 запроса — потолок").toBe(false);
    if (!r.ok) {
      expect(r.retryAfterSec).toBeGreaterThanOrEqual(96);                 // 600 − 500
      expect(r.retryAfterSec).toBeLessThanOrEqual(101);
    }
    expect(await counted(who)).toBe(3);
  });

  it("два чужих входа не закрывают друг друга и наш: у каждого свой счёт", async () => {
    const phone = newPhone();
    const sid = await staff(P + "e", phone);
    const mine = "s:" + sid;
    for (const who of ["s:999002", "s:999003"]) for (let i = 0; i < 3; i++) expect(await L.code.takeCodeRequest(who)).toEqual({ ok: true });
    expect((await L.code.takeCodeRequest("s:999002")).ok).toBe(false);
    expect((await L.code.takeCodeRequest("s:999003")).ok).toBe(false);
    for (let i = 0; i < 3; i++) expect(await L.code.takeCodeRequest(mine), `наш запрос ${i + 1}`).toEqual({ ok: true });
    expect((await L.code.takeCodeRequest(mine)).ok).toBe(false);
    expect(await counted("s:999002")).toBe(3);
    expect(await counted("s:999003")).toBe(3);
    expect(await counted(mine)).toBe(3);
  });
});
