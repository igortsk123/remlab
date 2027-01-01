import { spawn, type ChildProcess } from "node:child_process";
import { existsSync } from "node:fs";
import { createRequire } from "node:module";
import net from "node:net";
import path from "node:path";
import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { ADMIN_COOKIE, signAdminToken } from "../../../lib/admin/session";

// Z3159 (план Астры № 864, тип В, «Вход в Админ», состояние `postoyannyj`): независимая e2e-проверка уже работающего экрана `/admin/vhod`, шаг «Вход постоянным кодом»
// (форма `components/lk/LoginForm.tsx`, режим `admin`; ручка `/admin/enter`). Код экрана не трогаем и не подменяем: страница и ручка — настоящие (`next dev`).
// Вход в «Админ» проверяется по телефону и коду из переменных сервера `ADMIN_PHONES` / `ADMIN_CODES`, а не из базы: свой сервер спеки получает ВЫДУМАННЫЕ тестовые телефон и код
// (ниже), на прод и стенд они не попадают. Рабочих данных нет. Сбои «вход закрыт» и «сервер не ответил» — обрыв запроса в браузере (`page.route`), как в Z3108.
// Что нужно для запуска: пустая тестовая база со схемой `db/init` в `TEST_DATABASE_URL` (счёт ошибок входа и частота запросов лежат в базе); без неё вся спека пропускается.
// Сервер спека поднимает сама на свободном порту и гасит в конце. Состояния — из макета (`maket-vse/sverka-en-dannye/izvlecheno.json`, ключ `vhod`, состояние `postoyannyj`).

const KEY = "p6-z3159-test-only-owner-key-0123456789";        // ≥ 32 знаков; только для сервера этой спеки
const OTHER_KEY = "p6-z3159-another-test-key-9876543210zz";
const ADMIN_PHONE = "+7 900 555-01-01";                       // выдуманный, только для сервера этой спеки
const ADMIN_PHONE_DIGITS = "79005550101";
const STRANGER_PHONE = "+7 900 555-02-02";                    // не администратор
const CODE = "482915";                                        // выдуманный постоянный код администратора
const WRONG = "111111";
const WRONG_TEXT = "Неверный телефон или код. Проверьте и попробуйте ещё раз.";

/** Надписи шага на экране `postoyannyj` макета, которые работающий экран повторяет буквально. */
const MAKET_SOVPADAET = ["RemLab Админ", "Войти", "Получить код в Телеграме"];   // подписи полей «Телефон» и «Постоянный код» проверяются по полям ниже (по подписи, exact)
/** Строки макета, которых в работающем экране нет (см. test.fixme внизу и сдачу). */
const MAKET_H1 = "Постоянный код";
const MAKET_LEAD = "Телефон и код из 6 цифр";
const MAKET_SUB = "Нет доступа? Попросите подключить ваш телефон.";
const MAKET_TIP = "Постоянный код из 6 цифр вам выдали. Бот не нужен.";

let base = "";
let child: ChildProcess | null = null;
let vyvod = "";

const freePort = (): Promise<number> => new Promise((res, rej) => {
  const s = net.createServer();
  s.once("error", rej);
  s.listen(0, "127.0.0.1", () => { const p = (s.address() as net.AddressInfo).port; s.close(() => res(p)); });
});
const tokenFor = (key: string, now = Date.now()): string => signAdminToken(now, { ...process.env, TRIAL_OWN_KEY: key })!;

async function zhdatServer(): Promise<void> {
  const until = Date.now() + 150_000;
  while (Date.now() < until) {
    if (child?.exitCode !== null && child?.exitCode !== undefined) throw new Error(`сервер остановился (код ${child.exitCode}):\n${vyvod.slice(-1500)}`);
    try { await fetch(`${base}/admin/vhod`, { redirect: "manual" }); return; } catch { await new Promise((r) => setTimeout(r, 700)); }
  }
  throw new Error(`сервер не ответил за 150 с:\n${vyvod.slice(-1500)}`);
}

// служебный «объявитель» маршрутов Next (#__next-route-announcer__) тоже role=alert, но это не экран
const soobshenie = (page: Page) => page.locator('[role="alert"]:not(#__next-route-announcer__)');
// у подписи поля бывает знак обязательности после слова, поэтому — по началу подписи
const pole = (page: Page, imya: string) => page.getByLabel(new RegExp(`^${imya}`));
const vojti = (page: Page) => page.getByRole("button", { name: "Войти", exact: true });

/** Открыть вход и дойти до шага «постоянный код»: с первого шага (телефон) — по ссылке «Войти постоянным кодом». */
async function otkryt(page: Page): Promise<void> {
  await page.goto(`${base}/admin/vhod`);
  await page.getByRole("button", { name: "Войти постоянным кодом" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Вход постоянным кодом" })).toBeVisible({ timeout: 60_000 });
}

/** Телефон и код вводятся посимвольно: как человек, а не `fill` (поле кода само входит на 6-й цифре). */
async function vvesti(page: Page, imya: string, znachenie: string): Promise<void> {
  const p = pole(page, imya);
  await p.click();
  await p.pressSequentially(znachenie);
}

/** Есть сборка (.next/BUILD_ID, как в CI) — сервер проверки `next start`; нет — `next dev` (локально). */
const BUILT = existsSync(path.join(process.cwd(), ".next/BUILD_ID"));

test.describe("Вход в Админ · состояние «postoyannyj» (Z3159)", () => {
  test.skip(!process.env.TEST_DATABASE_URL, "нужна пустая тестовая база со схемой db/init в TEST_DATABASE_URL");
  test.describe.configure({ mode: "serial" });

  test.beforeAll(async () => {
    test.setTimeout(300_000);
    const port = await freePort();
    base = `http://127.0.0.1:${port}`;
    const next = createRequire(path.join(process.cwd(), "package.json")).resolve("next/dist/bin/next");
    // Есть сборка (.next/BUILD_ID, как в CI) — `next start`: `next dev` в той же папке переписывает общую `.next`, и уже запущенные
    // `next start` соседних проверок (/try на 3001–3003) перестают отвечать — так упали 5 e2e /try в части 3 после Z3826 (сборная 451). Правило — как у `e2e/lk/m4/pusto.spec.ts`.
    child = spawn(process.execPath, [next, BUILT ? "start" : "dev", "-p", String(port), "-H", "127.0.0.1"], {
      cwd: process.cwd(),
      env: {
        ...process.env,
        DATABASE_URL: process.env.TEST_DATABASE_URL,
        TRIAL_OWN_KEY: KEY,
        ADMIN_PHONES: ADMIN_PHONE_DIGITS,
        ADMIN_CODES: `${ADMIN_PHONE_DIGITS}:${CODE}`,
        NEXT_TELEMETRY_DISABLED: "1",
      },
      stdio: ["ignore", "pipe", "pipe"],
    });
    child.stdout?.on("data", (d: Buffer) => { vyvod = (vyvod + d.toString()).slice(-4000); });
    child.stderr?.on("data", (d: Buffer) => { vyvod = (vyvod + d.toString()).slice(-4000); });
    await zhdatServer();
    // прогрев: первая сборка страницы и ручки в dev занимает десятки секунд — не в счёт проверок (неверный код из прогрева не шлём: он считается в счёт ошибок)
    for (const u of ["/admin/vhod", "/admin/enter", "/admin/partners"]) await fetch(`${base}${u}`, { redirect: "manual" });
    await fetch(`${base}/admin/enter`, { method: "POST", headers: { "content-type": "application/json" }, body: "{}" });
  });
  test.afterAll(() => { child?.kill(); });

  test.describe("кто видит экран", () => {
    test("вход открыт всем без входа: форма (200); чужой ключ, просроченный вход и мусор вместо входа — тоже форма, не «Партнёры»", async ({ request }) => {
      const cookies: Record<string, string> = {
        "без входа": "",
        "подпись чужого ключа": `${ADMIN_COOKIE}=${tokenFor(OTHER_KEY)}`,
        "вход просрочен (3 часа назад)": `${ADMIN_COOKIE}=${tokenFor(KEY, Date.now() - 3 * 3600_000)}`,
        "мусор вместо входа": `${ADMIN_COOKIE}=1.2.3`,
      };
      for (const [кто, cookie] of Object.entries(cookies)) {
        const headers: Record<string, string> = cookie ? { cookie } : {};
        const r = await request.get(`${base}/admin/vhod`, { headers, maxRedirects: 0 });
        expect(r.status(), `форма входа: ${кто}`).toBe(200);
      }
    });

    test("контроль: уже вошедший (свой ключ) со входа уходит в «Партнёры», формы не видит", async ({ request }) => {
      const r = await request.get(`${base}/admin/vhod`, { headers: { cookie: `${ADMIN_COOKIE}=${tokenFor(KEY)}` }, maxRedirects: 0 });
      expect([302, 303, 307, 308], "код ответа").toContain(r.status());
      expect(r.headers().location ?? "").toMatch(/\/admin\/partners$/);
    });

    test("ручка входа: чужой Origin — 403; пустое тело и неизвестное действие — 400; старая ссылка с ключом (GET) — на форму без ключа", async ({ request }) => {
      const json = { "content-type": "application/json" };
      const body = JSON.stringify({ action: "verify", phone: ADMIN_PHONE, code: CODE, kind: "perm" });
      expect((await request.post(`${base}/admin/enter`, { headers: { ...json, origin: "https://chuzhoj.example" }, data: body })).status(), "чужой Origin с верным кодом").toBe(403);
      expect((await request.post(`${base}/admin/enter`, { headers: json, data: "{}" })).status(), "пустое тело").toBe(400);
      expect((await request.post(`${base}/admin/enter`, { headers: json, data: JSON.stringify({ action: "boom" }) })).status(), "неизвестное действие").toBe(400);
      expect((await request.post(`${base}/admin/enter`, { headers: json, data: JSON.stringify({ action: "verify", phone: ADMIN_PHONE, code: CODE, kind: "???" }) })).status(), "неизвестный вид кода").toBe(400);
      const g = await request.get(`${base}/admin/enter?o=sekret`, { maxRedirects: 0 });
      expect(g.status()).toBe(303);
      expect(g.headers().location).toBe("/admin/vhod");
    });

    test("экран не выдаёт, кто администратор: неверный код отвечает одинаково для администратора и для чужого телефона (401, та же строка)", async ({ request }) => {
      const json = { "content-type": "application/json" };
      const kak = async (phone: string) => {
        const r = await request.post(`${base}/admin/enter`, { headers: json, data: JSON.stringify({ action: "verify", phone, code: WRONG, kind: "perm" }) });
        return { status: r.status(), body: await r.json() };
      };
      const a = await kak(ADMIN_PHONE);
      const b = await kak(STRANGER_PHONE);
      expect(a.status).toBe(401);
      expect(b).toEqual(a);
      expect(JSON.stringify(a.body)).not.toContain(CODE);
    });
  });

  for (const [w, h] of [[375, 667], [768, 1024], [1600, 900], [1920, 1080]] as const) {
    test.describe(`ширина ${w}`, () => {
      test.use({ viewport: { width: w, height: h } });

      test("шаг «постоянный код»: надписи, поля, кнопки, страница не шире экрана, карточка целиком в окне; кадр в отчёт", async ({ page }, testInfo: TestInfo) => {
        const oshibki: string[] = [];
        page.on("pageerror", (e) => oshibki.push(e.message.slice(0, 140)));
        await otkryt(page);
        const нет: string[] = [];
        for (const надпись of MAKET_SOVPADAET) if (!(await page.getByText(надпись, { exact: true }).locator("visible=true").first().isVisible())) нет.push(надпись);
        expect(нет, "надписей макета нет на экране").toEqual([]);
        await expect(pole(page, "Телефон")).toBeVisible();
        await expect(pole(page, "Постоянный код")).toBeVisible();
        await expect(pole(page, "Постоянный код")).toHaveAttribute("placeholder", "6 цифр");
        await expect(vojti(page)).toBeVisible();
        await expect(page.getByRole("button", { name: "Получить код в Телеграме" })).toBeVisible();
        await expect(soobshenie(page), "сообщений об ошибке на чистом шаге нет").toHaveCount(0);
        expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), "прокрутка вбок, px").toBeLessThanOrEqual(1);
        // Прокрутки страницы мало: контейнер может прятать лишнее, не давая прокрутки, — поэтому поля и кнопки должны целиком лежать в окне по ширине.
        for (const [имя, loc] of [["поле «Телефон»", pole(page, "Телефон")], ["поле «Постоянный код»", pole(page, "Постоянный код")], ["кнопка «Войти»", vojti(page)], ["«Получить код в Телеграме»", page.getByRole("button", { name: "Получить код в Телеграме" })]] as const) {
          const b = (await loc.boundingBox())!;
          expect(b.x, `${имя}: левый край, px`).toBeGreaterThanOrEqual(-1);
          expect(b.x + b.width, `${имя}: правый край (окно ${w} px)`).toBeLessThanOrEqual(w + 1);
        }
        expect(oshibki, "ошибки страницы (не запросов)").toEqual([]);
        const кадр = await page.screenshot({ fullPage: true, path: testInfo.outputPath(`vhod-postoyannyj-${w}.png`) });
        await testInfo.attach(`vhod-postoyannyj-${w}`, { body: кадр, contentType: "image/png" });
      });

      // Правило 4 макетов (maket-vse/gajdlajn-ekrana.md): цель нажатия ≥ 44 px на 375 и 768 (на ПК ≥ 24).
      // Работающий экран на 768 даёт полям 40 px: общее правило 44 px (components/base/celi44.ts) включается только до 640 px (`max-sm`) — дефект экрана, не проверки.
      // Код здесь не правим, поэтому на 768 тест помечен «ожидаемо красный»: станет красным по-другому, когда правило распространят на планшет.
      test("цели нажатия: поля, «Войти», «Получить код в Телеграме» — ≥ 44 px на телефоне и планшете (на ПК ≥ 24)", async ({ page }) => {
        test.fail(w === 768, "дефект экрана: на 768 поля 40 px (правило 44 px включается только до 640 px, celi44.ts)");
        await otkryt(page);
        const мин = w < 1024 ? 44 : 24;
        const малы: string[] = [];
        for (const [имя, loc] of [["поле «Телефон»", pole(page, "Телефон")], ["поле «Постоянный код»", pole(page, "Постоянный код")], ["«Войти»", vojti(page)], ["«Получить код в Телеграме»", page.getByRole("button", { name: "Получить код в Телеграме" })]] as const) {
          const b = (await loc.boundingBox())!;
          if (b.height < мин - 0.5 || b.width < мин - 0.5) малы.push(`${имя}: ${Math.round(b.width)}×${Math.round(b.height)}`);
        }
        expect(малы, `цели меньше ${мин} px`).toEqual([]);
      });

      test("ничто не лежит поверх кнопок и полей; у каждого есть имя", async ({ page }) => {
        await otkryt(page);
        const закрыты: string[] = [];
        for (const [имя, loc] of [["поле «Телефон»", pole(page, "Телефон")], ["поле «Постоянный код»", pole(page, "Постоянный код")], ["«Войти»", vojti(page)], ["«Получить код в Телеграме»", page.getByRole("button", { name: "Получить код в Телеграме" })]] as const) {
          await loc.scrollIntoViewIfNeeded();
          const ok = await loc.evaluate((el) => {
            const r = el.getBoundingClientRect();
            const top = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
            return !!top && (el === top || el.contains(top) || top.contains(el));
          });
          if (!ok) закрыты.push(имя);
        }
        expect(закрыты, "закрыты другими элементами").toEqual([]);
        await expect(vojti(page), "кнопка «Войти» одна").toHaveCount(1);
      });
    });
  }

  test.describe("действия состояния (1600)", () => {
    test.use({ viewport: { width: 1600, height: 900 } });

    test("ошибки ввода до запроса: пустой телефон, неверный телефон, нет кода, короткий код — своя фраза каждой; запросов на сервер нет", async ({ page }) => {
      let запросов = 0;
      page.on("request", (r) => { if (r.url().endsWith("/admin/enter")) запросов += 1; });
      await otkryt(page);
      await vojti(page).click();
      await expect(soobshenie(page)).toHaveText("Введите номер телефона.");
      await vvesti(page, "Телефон", "123");
      await vojti(page).click();
      await expect(soobshenie(page)).toHaveText("Проверьте номер: он должен быть вида +7 900 123-45-67.");
      await pole(page, "Телефон").fill(ADMIN_PHONE);
      await vojti(page).click();
      await expect(soobshenie(page)).toHaveText("Введите 6 цифр кода.");
      await vvesti(page, "Постоянный код", "12345");
      await vojti(page).click();
      await expect(soobshenie(page)).toHaveText("Код — это 6 цифр.");
      await expect(soobshenie(page), "сообщение одно").toHaveCount(1);
      expect(запросов, "запросов на /admin/enter").toBe(0);
    });

    test("поле кода: буквы и знаки отбрасываются, больше 6 цифр не войдёт; код скрыт точками; сообщение гаснет, как только человек начал править", async ({ page }) => {
      await otkryt(page);
      const код = pole(page, "Постоянный код");
      await expect(код).toHaveAttribute("type", "password");
      await expect(код).toHaveAttribute("inputmode", "numeric");
      await expect(код).toHaveAttribute("autocomplete", "current-password");
      await expect(pole(page, "Телефон")).toHaveAttribute("type", "tel");
      await vvesti(page, "Постоянный код", "1a2-b3 4567");
      await expect(код).toHaveValue("123456");
      await vojti(page).click();   // телефона нет — фраза про телефон
      await expect(soobshenie(page)).toHaveText("Введите номер телефона.");
      await pole(page, "Телефон").pressSequentially("9");
      await expect(soobshenie(page), "сообщение гаснет при правке").toHaveCount(0);
    });

    test("телефон приводится к одному виду «+7 900 555-01-01», когда человек ушёл из поля", async ({ page }) => {
      await otkryt(page);
      await vvesti(page, "Телефон", "8 (900) 555 01 01");
      await pole(page, "Постоянный код").click();
      await expect(pole(page, "Телефон")).toHaveValue(ADMIN_PHONE);
    });

    test("неверный код (настоящий сервер): одна и та же фраза для администратора и для чужого телефона; форма остаётся, поля подсвечены, код очищать не нужно", async ({ page }) => {
      await otkryt(page);
      await vvesti(page, "Телефон", STRANGER_PHONE);
      await vvesti(page, "Постоянный код", WRONG);   // 6-я цифра сама отправляет
      await expect(soobshenie(page)).toHaveText(WRONG_TEXT, { timeout: 30_000 });
      await expect(soobshenie(page), "сообщение одно").toHaveCount(1);
      await expect(pole(page, "Телефон")).toHaveAttribute("aria-invalid", "true");
      await expect(pole(page, "Постоянный код")).toHaveAttribute("aria-invalid", "true");
      await expect(page).toHaveURL(/\/admin\/vhod$/);
      await expect(page.getByRole("heading", { level: 1, name: "Вход постоянным кодом" })).toBeVisible();
      await pole(page, "Телефон").fill(ADMIN_PHONE);
      await pole(page, "Постоянный код").fill("");
      await vvesti(page, "Постоянный код", "222222");
      await expect(soobshenie(page)).toHaveText(WRONG_TEXT, { timeout: 30_000 });
      await expect(page).toHaveURL(/\/admin\/vhod$/);
    });

    test("верный код: 6-я цифра сама входит — cookie входа выдана (только для сервера, без JS), человек попадает в «Партнёры»", async ({ page, context }) => {
      await otkryt(page);
      await vvesti(page, "Телефон", ADMIN_PHONE);
      await vvesti(page, "Постоянный код", CODE);
      await page.waitForURL(/\/admin\/partners/, { timeout: 60_000, waitUntil: "commit" });
      // без фильтра по адресу: под `next start` (боевой режим) cookie входа — `Secure`, а `context.cookies("http://…")` такие не отдаёт
      const куки = (await context.cookies()).find((c) => c.name === ADMIN_COOKIE && c.domain === new URL(base).hostname);
      expect(куки, "cookie входа выдана").toBeTruthy();
      expect(куки!.httpOnly, "cookie недоступна странице (HttpOnly)").toBe(true);
      expect(куки!.sameSite).toBe("Lax");
      expect(куки!.secure, "Secure — ровно у собранного (боевого) сервера").toBe(BUILT);
    });

    test("верный код кнопкой: код введён раньше телефона (автовхода нет) — потом телефон и «Войти» впускают", async ({ page }) => {
      await otkryt(page);
      await vvesti(page, "Постоянный код", CODE);
      await expect(page).toHaveURL(/\/admin\/vhod$/);   // телефона нет — сама не входит
      await vvesti(page, "Телефон", ADMIN_PHONE);
      await vojti(page).click();
      await page.waitForURL(/\/admin\/partners/, { timeout: 60_000, waitUntil: "commit" });
    });

    test("вход закрыт (429 от сервера): плашка со временем, «Войти» неактивна, это не ошибка поля", async ({ page }) => {
      await page.route("**/admin/enter", (route) => route.fulfill({ status: 429, contentType: "application/json", body: JSON.stringify({ error: "rate", retryAfterSec: 120 }) }));
      await otkryt(page);
      await vvesti(page, "Телефон", ADMIN_PHONE);
      await vvesti(page, "Постоянный код", WRONG);
      await expect(soobshenie(page)).toHaveText(/^Слишком много попыток\. Вход откроется в \d\d:\d\d\.$/, { timeout: 30_000 });
      await expect(vojti(page)).toBeDisabled();
      await expect(pole(page, "Телефон"), "поле не помечено ошибкой").not.toHaveAttribute("aria-invalid", "true");
    });

    test("сервер не ответил: «Не получилось. Попробуйте ещё раз.», кнопка снова доступна", async ({ page }) => {
      await page.route("**/admin/enter", (route) => route.abort("failed"));
      await otkryt(page);
      await vvesti(page, "Телефон", ADMIN_PHONE);
      await vvesti(page, "Постоянный код", WRONG);
      await expect(soobshenie(page)).toHaveText("Не получилось. Попробуйте ещё раз.", { timeout: 30_000 });
      await expect(vojti(page)).toBeEnabled();
    });

    test("переходы: «Получить код в Телеграме» — на шаг телефона, оттуда «Войти постоянным кодом» — обратно; ссылка «Вход для партнёров» на месте", async ({ page }) => {
      await otkryt(page);
      await page.getByRole("button", { name: "Получить код в Телеграме" }).click();
      await expect(page.getByRole("heading", { level: 1, name: "Вход в «Админ»" })).toBeVisible();
      await expect(page.getByRole("button", { name: "Войти постоянным кодом" })).toBeVisible();
      await expect(page.getByTestId("vhod-other")).toHaveAttribute("href", "/lk/vhod");
      await page.getByRole("button", { name: "Войти постоянным кодом" }).click();
      await expect(page.getByRole("heading", { level: 1, name: "Вход постоянным кодом" })).toBeVisible();
    });

    test("клавиатура: Tab идёт по порядку поля → «Войти» → «Получить код в Телеграме», кольцо фокуса видно, Enter в поле отправляет форму", async ({ page }) => {
      await otkryt(page);
      await pole(page, "Телефон").focus();
      const порядок: string[] = [];
      const фокус = async () => page.evaluate(() => {
        const el = document.activeElement as HTMLElement | null;
        if (!el) return "—";
        const cs = getComputedStyle(el);
        const кольцо = (cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) >= 2) || cs.boxShadow !== "none";
        return `${el.getAttribute("aria-label") || (el as HTMLInputElement).labels?.[0]?.textContent || el.textContent || el.tagName}|${кольцо ? "кольцо" : "без кольца"}`;
      });
      порядок.push(await фокус());
      for (let i = 0; i < 4; i++) { await page.keyboard.press("Tab"); порядок.push(await фокус()); }
      // Между полем кода и «Войти» стоит кнопка-глаз «показать код» (у неё подпись по-английски — отдельный тест test.fail ниже); знак «*» у подписей поля отбрасываем.
      expect(порядок.map((s) => s.split("|")[0]!.replace(/\s+/g, " ").replace(/\*$/, "").trim().slice(0, 40))).toEqual(["Телефон", "Постоянный код", "Toggle password visibility", "Войти", "Получить код в Телеграме"]);
      // У кнопки-глаза кольца фокуса нет (`focus:outline-hidden`, меняется только цвет значка) — отдельный тест test.fail ниже; здесь проверяем остальных.
      expect(порядок.filter((s) => s.endsWith("без кольца") && !s.startsWith("Toggle password visibility")), "у этих нет кольца фокуса").toEqual([]);
      await pole(page, "Телефон").fill(STRANGER_PHONE);
      await pole(page, "Постоянный код").fill("12345");
      await pole(page, "Постоянный код").press("Enter");
      await expect(soobshenie(page)).toHaveText("Код — это 6 цифр.");
    });

    test("доступность: один заголовок первого уровня, у каждого поля и кнопки есть имя, сообщение об ошибке одно и с ролью alert, логотип не мешает", async ({ page }) => {
      await otkryt(page);
      await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
      const без: string[] = [];
      for (const el of await page.locator("input:visible, button:visible, a:visible").all()) {
        const имя = await el.evaluate((n) => {
          const e = n as HTMLInputElement;
          return (e.getAttribute("aria-label") || e.labels?.[0]?.textContent || e.getAttribute("aria-labelledby") || e.textContent || "").trim();
        });
        if (!имя) без.push(await el.evaluate((n) => n.outerHTML.slice(0, 80)));
      }
      expect(без, "элементы без имени").toEqual([]);
      await vojti(page).click();
      await expect(soobshenie(page)).toHaveCount(1);
      await expect(soobshenie(page)).toHaveAttribute("role", "alert");
    });

    // Дефект экрана: у кнопки-глаза рядом с кодом подпись для чтения с экрана по-английски («Toggle password visibility» — components/base/input/input.tsx), экран русский.
    // Код не правим: тест «ожидаемо красный», станет красным по-другому, когда подпись переведут.
    test("подписи кнопок для чтения с экрана — по-русски (без латиницы)", async ({ page }) => {
      test.fail(true, "дефект экрана: кнопка-глаз у поля кода называется «Toggle password visibility» (input.tsx)");
      await otkryt(page);
      const латиница: string[] = [];
      for (const el of await page.locator("button:visible").all()) {
        const имя = (await el.getAttribute("aria-label")) ?? "";
        if (/[A-Za-z]{3,}/.test(имя)) латиница.push(имя);
      }
      expect(латиница, "кнопки с английской подписью").toEqual([]);
    });

    test("кнопка-глаз у поля кода: при переходе клавишей Tab виден контур или кольцо фокуса", async ({ page }) => {
      test.fail(true, "дефект экрана: у кнопки-глаза `focus:outline-hidden`, при фокусе меняется только цвет значка (input.tsx)");
      await otkryt(page);
      await pole(page, "Постоянный код").focus();
      await page.keyboard.press("Tab");
      const глаз = page.getByRole("button", { name: /visibility|глаз|показать/i });
      await expect(глаз).toBeFocused();
      const есть = await глаз.evaluate((el) => {
        const cs = getComputedStyle(el);
        return (cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) >= 2) || cs.boxShadow !== "none";
      });
      expect(есть, "контур или кольцо фокуса у кнопки-глаза").toBe(true);
    });

    // --- Расхождения работающего экрана с макетом (код не правим; причины — в сдаче) ---
    test.fixme("подписи полей как в макете: «Телефон» и «Постоянный код» без знака «*» (на экране «Телефон*», «Постоянный код*»)", async ({ page }) => {
      await otkryt(page);
      await expect(page.getByText("Телефон", { exact: true }).first()).toBeVisible();
      await expect(page.getByText("Постоянный код", { exact: true }).first()).toBeVisible();
    });

    test.fixme(`заголовок и подпись как в макете: «${MAKET_H1}» и «${MAKET_LEAD}» (на экране «Вход постоянным кодом» и «Телефон и постоянный код из 6 цифр, который вам выдали. Бот не нужен.»)`, async ({ page }) => {
      await otkryt(page);
      await expect(page.getByRole("heading", { level: 1, name: MAKET_H1, exact: true })).toBeVisible();
      await expect(page.getByText(MAKET_LEAD, { exact: true })).toBeVisible();
    });

    test.fixme(`подпись внизу как в макете: «${MAKET_SUB}» (на экране «Нет доступа? Попросите, чтобы вам подключили телефон.»)`, async ({ page }) => {
      await otkryt(page);
      await expect(page.getByText(MAKET_SUB, { exact: true })).toBeVisible();
    });

    test.fixme(`кнопка «?» у поля кода с подсказкой «${MAKET_TIP}» (на экране поля без «?» — пояснение только в подписи под заголовком)`, async ({ page }) => {
      await otkryt(page);
      await page.getByRole("button", { name: "Подсказка" }).first().click();
      await expect(page.getByText(MAKET_TIP, { exact: true })).toBeVisible();
    });
  });
});
