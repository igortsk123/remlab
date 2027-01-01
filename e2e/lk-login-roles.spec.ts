import { createHmac } from "node:crypto";
import postgres from "postgres";
import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";
import { TRIAL_DB, TRIAL_ETAZHI_BASE, TRIAL_ETAZHI_OWN_KEY } from "./trial-env";
import { cleanupLkRoles, LK_COMPANIES, LK_ROLE_CASES, seedLkRoles, type SeededLk, type SeededLkRole } from "./fixtures/lk-roles";
import { codeKey } from "../lib/secret-derive";
import { LK_COOKIE } from "../lib/lk/session";

// Z4048 · задача плана Астры №45 (О3 «Вход», тип В): сквозной вход в кабинет партнёра — НАСТОЯЩИЕ ручки `/api/lk/login/verify`, `/api/lk/session`, `/lk/exit`
// и настоящая форма `/lk/vhod` на настоящем сервере и в настоящей пустой базе (без подставных ответов и без Телеграма). Кто входит — вымышленные сотрудники
// `e2e/fixtures/lk-roles.ts` (телефоны 70000…, компании с меткой `e2e-lk-`): в «Альфе» администратор, бухгалтер и четыре агента, в «Бете» — чужие администратор, бухгалтер, агент.
// Что проверяется (каждое — ответ сервера и состояние базы, а не «страница открылась»):
//   1 · постоянный код: форма «Войти постоянным кодом» → кабинет «Лимит»; ручка выдаёт cookie; `/api/lk/session` называет компанию и роль; код НЕ гасится (вход повторяется);
//       каждая из восьми ролей входит в СВОЮ компанию и больше ни в чью; новый код отменяет старый;
//   2 · код из бота (в базу кладём подпись известного кода — так, как кладёт отправщик; сам Телеграм не нужен): вход один раз, тот же код второй раз — отказ; просроченный — отказ;
//       два живых кода одновременно — оба работают, каждый по разу («повтор» запроса кода не гасит прежний);
//   3 · ошибка: неверный код, чужой телефон и «коротковатый» код отвечают ОДНИМ И ТЕМ ЖЕ (`401 bad`, по ответу не видно, есть ли такой телефон); форма показывает ошибку и не входит;
//       пять неверных подряд с одного адреса закрывают вход этому адресу (429 `locked`, даже верный код не пускает), с другого адреса тот же верный код входит; верный ввод до пятой ошибки счёт обнуляет;
//       чужой Origin — 403 без cookie;
//   4 · остановленный сотрудник: выключенный не входит (тот же `401 bad`), а вход, открытый до выключения, сразу перестаёт работать; включили — работает снова;
//       отзыв входов (`sessions_after`) гасит прежние cookie, но не новые; остановленная КОМПАНИЯ входит и читает (кабинет открыт с пометкой «Работа с вами остановлена»), у работающей пометки нет;
//   5 · выход: «Выйти» в меню → страница входа, cookie погашена, `/api/lk/session` = 401, закрытая страница гонит на вход; выход с чужого Origin — 403, вход цел.
// Сервер — «второй» сервер e2e на тестовой базе (порт 3002, `TRIAL_OWN_KEY` из `trial-env.ts`; кода из бота на нём нет — форма честно говорит «только постоянный код»).
// Без `TEST_DATABASE_URL` проверки пропускаются, как у остальных на базе. Телефоны и коды в отчёты и кадры не попадают.

const B = TRIAL_ETAZHI_BASE;
const ORIGIN = new URL(B).origin;
const ENV = { ...process.env, TEST_DATABASE_URL: TRIAL_DB, TRIAL_OWN_KEY: TRIAL_ETAZHI_OWN_KEY } as NodeJS.ProcessEnv;
const ALFA = LK_COMPANIES.alfa.id;
const BETA = LK_COMPANIES.beta.id;

test.describe.configure({ mode: "serial" });
test.skip(!TRIAL_DB, "нужна тестовая база (TEST_DATABASE_URL)");

let pg: ReturnType<typeof postgres>;
let lk: SeededLk;

/** Подпись кода сотрудника — ровно как на сервере (`lib/lk/login-code.ts: codeHash`): HMAC на ключе кодов, внутри номер сотрудника и сам код. */
function hashOf(staffId: number, code: string): string {
  const key = codeKey(ENV);
  if (!key) throw new Error("нет ключа кодов в окружении теста");
  return createHmac("sha256", key).update(`lk-code|${staffId}|${code}`).digest("hex");
}
/** Постоянный код роли: шесть цифр, у каждой роли свой. */
const permOf = (r: SeededLkRole): string => `41${String(LK_ROLE_CASES.findIndex((c) => c.id === r.id) + 1).padStart(4, "0")}`;

let ipNo = Math.floor(Math.random() * 20000) * 2;   // у каждого запуска свой отрезок адресов: счётчики частоты в базе от прежнего запуска (повтор в CI) не мешают
/** Свой «адрес клиента» на каждую проверку: счётчики частоты и закрытия считаются по адресу, чужие проверки друг другу вход не закрывают. */
const newIp = (): string => `10.48.${Math.floor(++ipNo / 200)}.${(ipNo % 200) + 1}`;

async function setPerm(r: SeededLkRole, code = permOf(r)): Promise<void> {
  await pg`update partner_staff set code_hash = ${hashOf(r.staffId, code)}, code_set_at = now(), login_fails = 0, locked_until = null, active = true, sessions_after = null where id = ${r.staffId}`;
  await pg`delete from lk_login_fails where who = ${"s:" + r.staffId}`;
}
async function putTgCode(r: SeededLkRole, code: string, minutes = 10): Promise<void> {
  await pg`insert into lk_login_codes (staff_id, code_hash, expires_at) values (${r.staffId}, ${hashOf(r.staffId, code)}, now() + ${minutes} * interval '1 minute')`;
}

type Otvet = { status: number; body: Record<string, unknown>; cookie: string | null; setCookie: string };
async function verify(phone: string, code: string, kind: "perm" | "tg" | string, ip: string, origin: string = ORIGIN): Promise<Otvet> {
  const r = await fetch(`${B}/api/lk/login/verify`, {
    method: "POST",
    headers: { "content-type": "application/json", origin, "x-forwarded-for": ip },
    body: JSON.stringify({ phone, code, kind }),
  });
  const setCookie = r.headers.get("set-cookie") ?? "";
  const m = new RegExp(`${LK_COOKIE}=([^;]*)`).exec(setCookie);
  return { status: r.status, body: (await r.json().catch(() => ({}))) as Record<string, unknown>, cookie: m && m[1] ? m[1] : null, setCookie };
}
const phoneOf = (r: SeededLkRole): string => r.phone;
/** Кто по cookie: статус и тело ручки «кто вошёл». */
async function kto(cookie: string | null, ip = newIp()): Promise<{ status: number; body: { partner?: { id: string; name: string }; role?: string } }> {
  const r = await fetch(`${B}/api/lk/session`, { headers: { ...(cookie ? { cookie: `${LK_COOKIE}=${cookie}` } : {}), "x-forwarded-for": ip } });
  return { status: r.status, body: (await r.json().catch(() => ({}))) as { partner?: { id: string; name: string }; role?: string } };
}
/** Кто вошёл — запросом ИЗНУТРИ страницы: так уходит cookie браузера как у человека (на боевой сборке она Secure, и `page.request` по http её не шлёт). */
async function kogoVidit(page: Page): Promise<{ status: number; body: { partner?: { id: string; name: string }; role?: string } }> {
  return page.evaluate(async () => {
    const r = await fetch("/api/lk/session", { credentials: "same-origin" });
    return { status: r.status, body: await r.json().catch(() => ({})) };
  });
}
async function vojtiCookie(r: SeededLkRole): Promise<string> {
  const o = await verify(phoneOf(r), permOf(r), "perm", newIp());
  expect(o.status, "вход по постоянному коду").toBe(200);
  expect(o.cookie, "cookie входа выдана").toBeTruthy();
  return o.cookie!;
}
async function kontekst(browser: Browser, ip = newIp()): Promise<BrowserContext> {
  return browser.newContext({ extraHTTPHeaders: { "x-forwarded-for": ip } });
}
async function vojtiVBrauzere(context: BrowserContext, r: SeededLkRole): Promise<void> {
  await context.addCookies([{ name: LK_COOKIE, value: await vojtiCookie(r), url: B, httpOnly: true, sameSite: "Lax" }]);
}
/** Шаг «Вход постоянным кодом» формы: телефон и код (на шестой цифре форма отправляет сама). */
async function zapolnit(page: Page, phone: string, code: string): Promise<void> {
  await page.goto(`${B}/lk/vhod`);
  await page.getByRole("button", { name: "Войти постоянным кодом" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Вход постоянным кодом" })).toBeVisible();
  await page.getByLabel("Телефон").fill(`+${phone}`);
  await page.getByLabel("Постоянный код").fill(code);
}

test.beforeAll(async () => {
  pg = postgres(TRIAL_DB!, { max: 2, onnotice: () => undefined });
  lk = await seedLkRoles(pg, ENV);
});
test.beforeEach(async () => {
  // каждая проверка начинается с чистого: у всех ролей действует свой постоянный код, нет закрытий, нет кодов из бота, компании работают
  const ids = [...lk.byId.values()].map((r) => r.staffId);
  await pg`delete from lk_login_codes where staff_id = any(${ids})`;
  await pg`delete from lk_login_fails where who = any(${ids.map((i) => "s:" + i)})`;
  await pg`delete from lk_login_fails where who like ${"p:%"}`;   // выдуманные телефоны (их счёт тоже копится от запуска к запуску)
  await pg`delete from rate_limits where key like ${"lk-login:%"} or key like ${"lk-verify:%"} or key like ${"lk-code:%"}`;   // частота по адресам и запросам кода — с нуля
  await pg`update partners set stopped = false where id = any(${[ALFA, BETA]})`;
  for (const r of lk.byId.values()) await setPerm(r);
});
test.afterAll(async () => {
  if (!pg) return;
  const ids = [...lk.byId.values()].map((r) => r.staffId);
  await pg`delete from lk_login_codes where staff_id = any(${ids})`;
  await pg`delete from lk_login_fails where who = any(${ids.map((i) => "s:" + i)})`;
  await pg`update partners set stopped = false where id = any(${[ALFA, BETA]})`;
  await cleanupLkRoles(pg, ENV);
  await pg.end();
});

test.describe("Сквозной вход · постоянный код", () => {
  test("форма «Вход постоянным кодом»: телефон и код → кабинет «Лимит», ручка «кто вошёл» называет компанию и роль", async ({ browser }) => {
    const admin = lk.get("alfa", "admin");
    const context = await kontekst(browser);
    const page = await context.newPage();
    await zapolnit(page, phoneOf(admin), permOf(admin));
    await page.waitForURL(`${B}/lk/limit`);
    await expect(page.getByRole("heading", { level: 1, name: "Лимит" })).toBeVisible();
    const cookies = await context.cookies();
    expect(cookies.find((c) => c.name === LK_COOKIE)?.httpOnly, "cookie входа закрыта от скриптов страницы").toBe(true);
    const whoami = await kogoVidit(page);
    expect(whoami.status).toBe(200);
    expect(whoami.body).toMatchObject({ partner: { id: ALFA, name: LK_COMPANIES.alfa.name }, role: "admin" });
    await context.close();
  });

  test("главная кнопка формы без кода и с кодом не из шести цифр — ошибка на месте, запрос не уходит", async ({ browser }) => {
    const admin = lk.get("alfa", "admin");
    const context = await kontekst(browser);
    const page = await context.newPage();
    let zaprosov = 0;
    await page.route("**/api/lk/login/verify", (route) => { zaprosov += 1; return route.continue(); });
    await page.goto(`${B}/lk/vhod`);
    await page.getByRole("button", { name: "Войти постоянным кодом" }).click();
    await page.getByLabel("Телефон").fill(`+${phoneOf(admin)}`);
    await page.getByRole("button", { name: "Войти", exact: true }).click();
    await expect(page.locator("form [role=\"alert\"]")).toContainText("Введите 6 цифр кода.");
    await page.getByLabel("Постоянный код").fill("12345");
    await page.getByRole("button", { name: "Войти", exact: true }).click();
    await expect(page.locator("form [role=\"alert\"]")).toContainText("Код — это 6 цифр.");
    expect(zaprosov, "пока код не из шести цифр, на сервер ничего не уходит").toBe(0);
    await context.close();
  });

  test("каждая из восьми ролей входит в СВОЮ компанию и больше ни в чью; роль в ответе — администратор или «не администратор»", async () => {
    expect(lk.byId.size).toBe(9);
    for (const r of lk.byId.values()) {
      const o = await verify(phoneOf(r), permOf(r), "perm", newIp());
      expect(o.status, `${r.id}: вход`).toBe(200);
      const who = await kto(o.cookie);
      expect(who.status, `${r.id}: кто вошёл`).toBe(200);
      expect(who.body.partner?.id, `${r.id}: своя компания`).toBe(r.company === "alfa" ? ALFA : BETA);
      expect(who.body.role, `${r.id}: роль для старых потребителей`).toBe(r.staffRole === "admin" ? "admin" : "accountant");
    }
  });

  test("постоянный код не гасится (вход повторяется); новый код отменяет старый — старый отвечает так же, как неверный", async () => {
    const r = lk.get("alfa", "accountant");
    const ip = newIp();
    expect((await verify(phoneOf(r), permOf(r), "perm", ip)).status).toBe(200);
    expect((await verify(phoneOf(r), permOf(r), "perm", ip)).status, "повторный вход тем же постоянным кодом").toBe(200);
    await setPerm(r, "987654");
    const staryj = await verify(phoneOf(r), permOf(r), "perm", ip);
    expect(staryj.status, "старый код после выдачи нового").toBe(401);
    expect(staryj.body).toEqual({ error: "bad" });
    expect(staryj.cookie, "при отказе cookie нет").toBeNull();
    expect((await verify(phoneOf(r), "987654", "perm", ip)).status, "новый код").toBe(200);
  });
});

test.describe("Сквозной вход · код из бота и повтор", () => {
  test("код из бота входит один раз: тот же код второй раз — отказ; просроченный — отказ", async () => {
    const r = lk.get("alfa", "agent-full");
    const ip = newIp();
    await putTgCode(r, "246802");
    const pervyj = await verify(phoneOf(r), "246802", "tg", ip);
    expect(pervyj.status).toBe(200);
    expect((await kto(pervyj.cookie)).body.partner?.id).toBe(ALFA);
    const [zapis] = await pg`select used_at from lk_login_codes where staff_id = ${r.staffId}`;
    expect(zapis?.used_at, "использованный код помечен в базе").not.toBeNull();
    const vtoroj = await verify(phoneOf(r), "246802", "tg", ip);
    expect(vtoroj.status, "тот же код повторно").toBe(401);
    expect(vtoroj.body).toEqual({ error: "bad" });
    await putTgCode(r, "135791", -1);
    expect((await verify(phoneOf(r), "135791", "tg", ip)).status, "просроченный код (срок вышел минуту назад)").toBe(401);
  });

  test("повторный запрос кода прежний не гасит: два живых кода, каждый работает по одному разу", async () => {
    const r = lk.get("alfa", "agent-try");
    const ip = newIp();
    await putTgCode(r, "111222");
    await putTgCode(r, "333444");
    expect((await verify(phoneOf(r), "333444", "tg", ip)).status, "новый код").toBe(200);
    expect((await verify(phoneOf(r), "111222", "tg", ip)).status, "прежний код, ещё живой").toBe(200);
    expect((await verify(phoneOf(r), "333444", "tg", ip)).status, "новый код второй раз").toBe(401);
    expect((await verify(phoneOf(r), "111222", "tg", ip)).status, "прежний код второй раз").toBe(401);
  });

  test("кнопка «Получить код в Телеграме» на сервере без бота честно отправляет к постоянному коду; сервер не выдаёт телефон без бота", async ({ browser }) => {
    const admin = lk.get("alfa", "admin");
    const ip = newIp();
    const zapros = await fetch(`${B}/api/lk/login`, { method: "POST", headers: { "content-type": "application/json", origin: ORIGIN, "x-forwarded-for": ip }, body: JSON.stringify({ phone: phoneOf(admin) }) });
    expect(zapros.status).toBe(200);
    const est = (await zapros.json()) as { state?: string };
    expect(["sent", "no_bot"], "ответ не выдаёт, настоящий ли телефон").toContain(est.state);
    const net = await fetch(`${B}/api/lk/login`, { method: "POST", headers: { "content-type": "application/json", origin: ORIGIN, "x-forwarded-for": newIp() }, body: JSON.stringify({ phone: "70000999999" }) });
    expect(((await net.json()) as { state?: string }).state, "выдуманный телефон отвечает так же, как настоящий").toBe(est.state);
    const context = await kontekst(browser);
    const page = await context.newPage();
    await page.goto(`${B}/lk/vhod`);
    await page.getByLabel("Телефон").fill(`+${phoneOf(admin)}`);
    await page.getByRole("button", { name: "Получить код в Телеграме" }).click();
    if (est.state === "no_bot") {
      await expect(page.getByRole("heading", { level: 1, name: "Вход постоянным кодом" })).toBeVisible();
      await expect(page.getByRole("status")).toContainText("Код из Телеграма пока не подключён");
    } else {
      await expect(page.getByRole("heading", { level: 1, name: "Введите код из Телеграма" })).toBeVisible();
    }
    await context.close();
  });
});

test.describe("Сквозной вход · ошибки", () => {
  test("неверный код, чужой телефон и неверный вид кода отвечают одним и тем же; по ответу не видно, есть ли такой телефон", async () => {
    const r = lk.get("alfa", "admin");
    const ip = newIp();
    const nevernyj = await verify(phoneOf(r), "000001", "perm", ip);
    const chuzhoj = await verify("70000999998", permOf(r), "perm", ip);
    const kortkij = await verify(phoneOf(r), "12345", "perm", ip);
    for (const o of [nevernyj, chuzhoj, kortkij]) {
      expect(o.status).toBe(401);
      expect(o.body).toEqual({ error: "bad" });
      expect(o.cookie, "входа нет").toBeNull();
    }
    const bezVida = await verify(phoneOf(r), permOf(r), "???", ip);
    expect(bezVida.status, "вид кода не назван — это ошибка запроса").toBe(400);
    expect(bezVida.cookie).toBeNull();
  });

  test("форма на неверный код показывает ошибку и остаётся на входе; кабинет без входа закрыт", async ({ browser }) => {
    const admin = lk.get("alfa", "admin");
    const context = await kontekst(browser);
    const page = await context.newPage();
    await zapolnit(page, phoneOf(admin), "000002");
    await expect(page.locator("form [role=\"alert\"]")).toContainText("Неверный телефон или код. Проверьте и попробуйте ещё раз.");
    await expect(page).toHaveURL(`${B}/lk/vhod`);
    expect((await context.cookies()).find((c) => c.name === LK_COOKIE), "cookie входа не выдана").toBeUndefined();
    await page.goto(`${B}/lk/limit`);
    await expect(page, "закрытая страница без входа гонит на вход").toHaveURL(`${B}/lk/vhod`);
    expect((await kto(null)).status, "ручка «кто вошёл» без входа").toBe(401);
    await context.close();
  });

  test("пять неверных подряд с одного адреса закрывают вход этому адресу (даже верный код не пускает); с другого адреса тот же верный код входит", async () => {
    const r = lk.get("alfa", "agent-none");
    const ip = newIp();
    for (let i = 0; i < 4; i++) expect((await verify(phoneOf(r), `00000${i}`, "perm", ip)).status, `неверный №${i + 1}`).toBe(401);
    expect((await verify(phoneOf(r), "000004", "perm", ip)).status, "пятый неверный закрывает вход — ответ уже «закрыто»").toBe(429);
    const zakryt = await verify(phoneOf(r), permOf(r), "perm", ip);
    expect(zakryt.status, "верный код с закрытого адреса").toBe(429);
    expect(zakryt.body).toEqual({ error: "locked" });
    expect(zakryt.cookie).toBeNull();
    const drugoj = await verify(phoneOf(r), permOf(r), "perm", newIp());
    expect(drugoj.status, "тот же верный код с другого адреса").toBe(200);
  });

  test("верный ввод до пятой ошибки счёт обнуляет: 4 неверных, верный, ещё 4 неверных — вход не закрыт", async () => {
    const r = lk.get("alfa", "agent-api");
    const ip = newIp();
    for (let i = 0; i < 4; i++) expect((await verify(phoneOf(r), `11111${i}`, "perm", ip)).status).toBe(401);
    expect((await verify(phoneOf(r), permOf(r), "perm", ip)).status).toBe(200);
    for (let i = 0; i < 4; i++) expect((await verify(phoneOf(r), `22222${i}`, "perm", ip)).status, `неверный после обнуления №${i + 1}`).toBe(401);
    expect((await verify(phoneOf(r), permOf(r), "perm", ip)).status, "вход не закрыт: четыре ошибки после обнуления — это ещё не пять").toBe(200);
  });

  test("чужой Origin — 403 без cookie (и у входа, и у запроса кода); своего Origin нет вовсе — работает (вызов с сервера)", async () => {
    const r = lk.get("alfa", "admin");
    const chuzhoj = await verify(phoneOf(r), permOf(r), "perm", newIp(), "https://evil.example");
    expect(chuzhoj.status).toBe(403);
    expect(chuzhoj.cookie).toBeNull();
    const zapros = await fetch(`${B}/api/lk/login`, { method: "POST", headers: { "content-type": "application/json", origin: "https://evil.example", "x-forwarded-for": newIp() }, body: JSON.stringify({ phone: phoneOf(r) }) });
    expect(zapros.status).toBe(403);
  });
});

test.describe("Сквозной вход · остановленный сотрудник и компания", () => {
  test("выключенный сотрудник не входит (тот же 401 bad); вход, открытый до выключения, сразу перестаёт работать; включили — работает снова", async () => {
    const r = lk.get("alfa", "accountant");
    const ip = newIp();
    const cookie = await vojtiCookie(r);
    expect((await kto(cookie)).status, "до выключения вход действует").toBe(200);
    await pg`update partner_staff set active = false where id = ${r.staffId}`;
    expect((await kto(cookie)).status, "выключили — открытый вход закрылся сразу, не через 12 часов").toBe(401);
    const o = await verify(phoneOf(r), permOf(r), "perm", ip);
    expect(o.status, "верный код выключенного").toBe(401);
    expect(o.body, "отказ такой же, как у неверного кода: по нему не видно, что сотрудник есть").toEqual({ error: "bad" });
    expect(o.cookie).toBeNull();
    await pg`update partner_staff set active = true where id = ${r.staffId}`;
    expect((await kto(cookie)).status, "включили — прежний вход снова действует").toBe(200);
    expect((await verify(phoneOf(r), permOf(r), "perm", ip)).status, "и код снова пускает").toBe(200);
  });

  test("отзыв входов (`sessions_after`) гасит прежние cookie, но не те, что выданы после", async () => {
    const r = lk.get("alfa", "agent-full");
    const staryj = await vojtiCookie(r);
    expect((await kto(staryj)).status).toBe(200);
    await pg`update partner_staff set sessions_after = now() + interval '2 seconds' where id = ${r.staffId}`;
    expect((await kto(staryj)).status, "вход, открытый до отзыва").toBe(401);
    await new Promise((res) => setTimeout(res, 2500));
    const novyj = await vojtiCookie(r);
    expect((await kto(novyj)).status, "вход после отзыва").toBe(200);
    expect((await kto(staryj)).status, "прежний так и остаётся закрытым").toBe(401);
  });

  test("остановленная КОМПАНИЯ входит и читает: кабинет открыт с пометкой «Работа с вами остановлена»; у работающей компании пометки нет", async ({ browser }) => {
    const admin = lk.get("alfa", "admin");
    await pg`update partners set stopped = true where id = ${ALFA}`;
    const context = await kontekst(browser);
    const page = await context.newPage();
    await vojtiVBrauzere(context, admin);
    await page.goto(`${B}/lk/limit`);
    await expect(page, "остановленную не выкидывает на вход").toHaveURL(`${B}/lk/limit`);
    expect((await kogoVidit(page)).status, "остановленная компания читает").toBe(200);
    await expect(page.getByRole("note")).toContainText("Работа с вами остановлена.");
    await context.close();
    await pg`update partners set stopped = false where id = ${ALFA}`;
    const ctx2 = await kontekst(browser);
    const page2 = await ctx2.newPage();
    await vojtiVBrauzere(ctx2, admin);
    await page2.goto(`${B}/lk/limit`);
    await expect(page2.getByRole("heading", { level: 1, name: "Лимит" })).toBeVisible();
    await expect(page2.getByRole("note").filter({ hasText: "Работа с вами остановлена" })).toHaveCount(0);
    await ctx2.close();
    const bez = await verify(phoneOf(lk.get("beta", "admin")), permOf(lk.get("beta", "admin")), "perm", newIp());
    expect(bez.status, "чужая работающая компания входит как обычно").toBe(200);
  });
});

test.describe("Сквозной вход · выход", () => {
  test("«Выйти» в меню → страница входа; cookie погашена, ручка «кто вошёл» = 401, закрытая страница гонит на вход", async ({ browser }) => {
    const admin = lk.get("alfa", "admin");
    const context = await kontekst(browser);
    const page = await context.newPage();
    await vojtiVBrauzere(context, admin);
    await page.goto(`${B}/lk/limit`);
    await expect(page.getByRole("heading", { level: 1, name: "Лимит" })).toBeVisible();
    await page.setViewportSize({ width: 1440, height: 900 });
    // с клавиатуры: фокус на «Выйти» и Enter (заодно видно, что кнопка достижима без мыши; у сервера разработки поверх страницы лежит служебный слой, он перехватывает щелчок мыши)
    await page.getByRole("button", { name: "Выйти" }).first().focus();
    await page.keyboard.press("Enter");
    await page.waitForURL(`${B}/lk/vhod`);
    expect((await context.cookies()).find((c) => c.name === LK_COOKIE && c.value !== ""), "cookie входа погашена").toBeUndefined();
    expect((await kogoVidit(page)).status, "ручка «кто вошёл» после выхода").toBe(401);
    await page.goto(`${B}/lk/limit`);
    await expect(page, "закрытая страница после выхода").toHaveURL(`${B}/lk/vhod`);
    await context.close();
  });

  test("выход только POST и только со своего Origin: ссылкой выйти нельзя, чужая страница сотрудника не выкинет (403, вход цел)", async () => {
    const admin = lk.get("alfa", "admin");
    const cookie = await vojtiCookie(admin);
    const chuzhoj = await fetch(`${B}/lk/exit`, { method: "POST", redirect: "manual", headers: { origin: "https://evil.example", cookie: `${LK_COOKIE}=${cookie}` } });
    expect(chuzhoj.status).toBe(403);
    expect(chuzhoj.headers.get("set-cookie"), "cookie не тронута").toBeNull();
    expect((await kto(cookie)).status, "вход цел").toBe(200);
    const get = await fetch(`${B}/lk/exit`, { redirect: "manual", headers: { cookie: `${LK_COOKIE}=${cookie}` } });
    expect(get.status, "ссылкой (GET) выйти нельзя").toBeGreaterThanOrEqual(400);
    expect((await kto(cookie)).status, "после GET вход цел").toBe(200);
    const svoj = await fetch(`${B}/lk/exit`, { method: "POST", redirect: "manual", headers: { origin: ORIGIN, cookie: `${LK_COOKIE}=${cookie}` } });
    expect(svoj.status).toBe(303);
    expect(svoj.headers.get("location")).toMatch(/\/lk\/vhod$/);
    expect(svoj.headers.get("set-cookie") ?? "", "cookie гасится (Max-Age=0)").toMatch(/Max-Age=0/);
  });
});
