import { promises as fs } from "node:fs";
import { spawn, type ChildProcess } from "node:child_process";
import path from "node:path";
import { expect, test, type Locator, type Page } from "@playwright/test";
import postgres from "postgres";
import { ADMIN_TTL_MS, signAdminToken } from "../../../lib/admin/session";

// Z3161 (план Астры № 867, тип В): независимая e2e-проверка УЖЕ работающего экрана «Вход в Админ», состояние «постоянный код» (макет M16/vhod, ключ postoyannyj-podskazka).
// Действия: шаг открывается ссылкой «Войти постоянным кодом», пустые и кривые значения, неверный код, верный вход и повторный заход, возврат к коду из Телеграма.
// Права: без входа — форма; с чужой или просроченной кукой — то же; со своей — сразу «Партнёры». Ширины 375/768/1600/1920 без горизонтальной прокрутки,
// доступность (подписи полей, порядок Tab, видимый фокус, цели ≥ 44 px на телефоне), кадр на каждую ширину в папку отчёта. Код экрана не меняется.
// Данные: телефон и постоянный код — условные, живут только в переменных СВОЕГО сервера на своём порту (VHOD_E2E_PORT); в базе только пустые таблицы
// db/init (TEST_DATABASE_URL) и счётчики попыток, настоящих людей, стенда и рабочей базы нет.
// Чего здесь нет: подсказки «?» (см. test.fixme внизу) — кнопки «?» в форме входа ещё нет, это отдельная задача плана (тип Б).

const DB = process.env.TEST_DATABASE_URL;
test.skip(!DB, "нужна TEST_DATABASE_URL (пустая тестовая база)");
test.describe.configure({ mode: "default" });   // один сбой не прячет остальные; воркер один, сервер общий

const PORT = Number(process.env.VHOD_E2E_PORT) || 3013;
const BASE = `http://127.0.0.1:${PORT}`;
const OWN_KEY = "e2e-vhod-own-key-0123456789abcdef0123456789";
const PHONE = "+7 900 000-00-01";          // условный номер, не человек
const CODE = "246813";                       // условный постоянный код
const WRONG = "135790";
const WIDTHS = [375, 768, 1600, 1920] as const;

let server: ChildProcess | null = null;

async function waitUp(): Promise<void> {
  const end = Date.now() + 120_000;
  while (Date.now() < end) {
    try {
      if ((await fetch(`${BASE}/admin/vhod`)).status < 500) return;
    } catch {
      // сервер ещё не поднялся
    }
    await new Promise((r) => setTimeout(r, 1000));
  }
  throw new Error("сервер приложения не поднялся за 120 с");
}

test.beforeAll(async () => {
  const pg = postgres(DB!, { max: 2, onnotice: () => undefined });
  try {
    const dir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(dir)).filter((n) => /^\d{3}-.*\.sql$/.test(n)).sort()) await tx.unsafe(await fs.readFile(path.join(dir, f), "utf8"));
    });
  } finally {
    await pg.end();
  }
  // сервер — напрямую и своей группой процессов, чтобы погасить целиком; вход по телефону и постоянному коду включён только у него
  // есть сборка (CI, `pnpm build`) — `next start`; нет (быстрая проверка на cpu1 без полной сборки) — `next dev`
  const built = await fs.stat(path.join(process.cwd(), ".next/BUILD_ID")).then(() => true, () => false);
  server = spawn(process.execPath, [path.join(process.cwd(), "node_modules/next/dist/bin/next"), built ? "start" : "dev", "-p", String(PORT)], {
    env: { ...process.env, DATABASE_URL: DB!, TRIAL_OWN_KEY: OWN_KEY, ADMIN_PHONES: PHONE, ADMIN_CODES: `${PHONE}:${CODE}`, REMLAB_FAKE_AI: "1" },
    stdio: "ignore",
    detached: true,
  });
  await waitUp();
  // прогрев: в `next dev` ручка входа собирается при первом запросе (десятки секунд) — чтобы это не съедало ожидания в тестах
  await fetch(`${BASE}/admin/enter`, { method: "POST", headers: { Origin: BASE, "content-type": "application/json" }, body: "{}" }).catch(() => undefined);
});

test.afterAll(async () => {
  if (server?.pid) {
    try {
      process.kill(-server.pid);
    } catch {
      server.kill();
    }
  }
});

/** Баннер cookie уже закрыт (как e2e/cookies-seen.json, но для этого порта). */
async function seen(page: Page): Promise<void> {
  await page.addInitScript(() => localStorage.setItem("remlab-cookies", "ok"));
}

/** Шаг «постоянный код»: с формы телефона по ссылке. */
async function openPerm(page: Page): Promise<void> {
  await seen(page);
  await page.goto(`${BASE}/admin/vhod`);
  await page.getByRole("button", { name: "Войти постоянным кодом" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Вход постоянным кодом" })).toBeVisible();
}

/** Сообщение об ошибке формы: role=alert, но не пустой «объявитель маршрута» Next (`#__next-route-announcer__`, тоже role=alert). */
const alertBox = (page: Page) => page.locator("[role=alert]:not(#__next-route-announcer__)");
const phoneBox = (page: Page) => page.getByLabel("Телефон");
const codeBox = (page: Page) => page.getByLabel(/^Постоянный код/);
const enterBtn = (page: Page) => page.getByRole("button", { name: "Войти", exact: true });

test.describe("что на экране", () => {
  test("шаг открывается ссылкой: заголовок, подпись, два поля, кнопка, ссылка назад, «Нет доступа»", async ({ page }) => {
    await openPerm(page);
    await expect(page.getByText("RemLab Админ", { exact: true })).toBeVisible();
    await expect(page.getByText("Телефон и постоянный код из 6 цифр, который вам выдали. Бот не нужен.")).toBeVisible();
    await expect(phoneBox(page)).toHaveAttribute("placeholder", "+7 900 123-45-67");
    await expect(codeBox(page)).toHaveAttribute("placeholder", "6 цифр");
    await expect(codeBox(page)).toHaveAttribute("type", "password");
    await expect(codeBox(page)).toHaveAttribute("maxlength", "6");
    await expect(enterBtn(page)).toBeVisible();
    await expect(page.getByRole("button", { name: "Получить код в Телеграме" })).toBeVisible();
    await expect(page.getByText(/Нет доступа\?/)).toBeVisible();
    await expect(alertBox(page)).toHaveCount(0);
  });

  test("«Получить код в Телеграме» ведёт на форму телефона и не входит сам", async ({ page }) => {
    await openPerm(page);
    await page.getByRole("button", { name: "Получить код в Телеграме" }).click();
    await expect(page.getByRole("button", { name: "Получить код в Телеграме" })).toHaveCount(1);
    await expect(page.getByRole("heading", { level: 1, name: "Вход в «Админ»" })).toBeVisible();
    await expect(page).toHaveURL(`${BASE}/admin/vhod`);
  });
});

test.describe("действия", () => {
  test("пусто и кривое: подсказка под полем, запрос на сервер не уходит", async ({ page }) => {
    await openPerm(page);
    let posts = 0;
    page.on("request", (r) => { if (r.method() === "POST" && r.url().includes("/admin/enter")) posts += 1; });
    await enterBtn(page).click();
    await expect(alertBox(page)).toHaveText("Введите номер телефона.");
    await phoneBox(page).fill("+7 900 123-4");
    await enterBtn(page).click();
    await expect(alertBox(page)).toHaveText("Проверьте номер: он должен быть вида +7 900 123-45-67.");
    await phoneBox(page).fill(PHONE);
    await enterBtn(page).click();
    await expect(alertBox(page)).toHaveText("Введите 6 цифр кода.");
    await codeBox(page).fill("12345");
    await enterBtn(page).click();
    await expect(alertBox(page)).toHaveText("Код — это 6 цифр.");
    expect(posts).toBe(0);
  });

  test("в поле кода остаются только цифры, не больше шести", async ({ page }) => {
    await openPerm(page);
    await codeBox(page).pressSequentially("a1b2-3");
    await expect(codeBox(page)).toHaveValue("123");
    await codeBox(page).fill("");
    await codeBox(page).pressSequentially("12345");
    await expect(codeBox(page)).toHaveValue("12345");
  });

  test("неверный код: одно и то же сообщение для своего и чужого телефона, кука не выдана, остаёмся на форме", async ({ page, context }) => {
    await openPerm(page);
    await phoneBox(page).fill(PHONE);
    await codeBox(page).fill(WRONG);             // шестая цифра отправляет сама
    const own = alertBox(page);
    await expect(own).toHaveText("Неверный телефон или код. Проверьте и попробуйте ещё раз.");
    await phoneBox(page).fill("+7 900 000-00-02");
    await codeBox(page).fill("");                 // то же значение поверх прежнего поле не считает изменением — сперва очищаем
    await codeBox(page).fill(WRONG);
    await expect(own).toHaveText("Неверный телефон или код. Проверьте и попробуйте ещё раз.");   // по ответу не видно, есть ли такой телефон
    expect((await context.cookies()).some((c) => c.name === "lk_admin")).toBe(false);   // без адреса: в сборке (production) кука с Secure на http по адресу не отдаётся, и проверка шла бы вхолостую
    await expect(page).toHaveURL(`${BASE}/admin/vhod`);
  });

  test("верный телефон и постоянный код: кука входа, переход в «Партнёры», повторный заход на вход ведёт туда же", async ({ page, context }) => {
    await openPerm(page);
    await phoneBox(page).fill(PHONE);
    await codeBox(page).fill(CODE);
    await page.waitForURL(`${BASE}/admin/partners`);
    const c = (await context.cookies()).find((x) => x.name === "lk_admin");
    expect(c, "кука входа «Админ»").toBeTruthy();
    expect(c!.httpOnly).toBe(true);
    expect(c!.value).not.toContain(PHONE.replace(/\D/g, ""));       // полного номера в куке нет, только маска
    await page.goto(`${BASE}/admin/vhod`);
    await expect(page).toHaveURL(`${BASE}/admin/partners`);
  });
});

test.describe("права: кто видит форму, кто нет", () => {
  test("без входа — форма, закрытые страницы недоступны", async ({ page, request }) => {
    await seen(page);
    const r = await page.goto(`${BASE}/admin/vhod`);
    expect(r!.status()).toBe(200);
    await expect(page.getByRole("heading", { level: 1, name: "Вход в «Админ»" })).toBeVisible();
    expect((await request.get(`${BASE}/admin/partners`, { maxRedirects: 0 })).status()).toBe(404);   // без входа Админ не показывает, что он есть
  });

  test("чужая, битая и просроченная кука — форма, не «Партнёры»; годная до срока — уводит на «Партнёры»", async ({ page, context }) => {
    await seen(page);
    // просроченная — НАСТОЯЩЕЙ подписью (ключ тот же, что у сервера): иначе её отбила бы сверка подписи, и «срок не проверяется» осталось бы зелёным
    const env: NodeJS.ProcessEnv = { ...process.env, TRIAL_OWN_KEY: OWN_KEY };
    const prosrochena = signAdminToken(Date.now() - ADMIN_TTL_MS - 3_600_000, env);
    const godnaya = signAdminToken(Date.now(), env);
    expect(prosrochena, "подпись просроченной куки получена").toBeTruthy();
    expect(godnaya, "подпись годной куки получена").toBeTruthy();
    for (const value of ["0".repeat(64), `${Date.now() + 3_600_000}.${"0".repeat(64)}`, prosrochena!]) {
      await context.clearCookies();
      await context.addCookies([{ name: "lk_admin", value, url: BASE }]);
      await page.goto(`${BASE}/admin/vhod`);
      await expect(page.getByRole("heading", { level: 1, name: "Вход в «Админ»" })).toBeVisible();
      await expect(page).toHaveURL(`${BASE}/admin/vhod`);
    }
    // парная проверка: подпись настоящая и срок не вышел — страница входа уводит на «Партнёры» (значит, просроченная выше отбита именно сроком)
    await context.clearCookies();
    await context.addCookies([{ name: "lk_admin", value: godnaya!, url: BASE }]);
    await page.goto(`${BASE}/admin/vhod`);
    await expect(page).toHaveURL(`${BASE}/admin/partners`);
  });

  test("чужой Origin у ручки входа — 403, без куки", async ({ request }) => {
    const r = await request.post(`${BASE}/admin/enter`, { data: { action: "verify", phone: PHONE, code: CODE, kind: "perm" }, headers: { Origin: "https://evil.example" } });
    expect(r.status()).toBe(403);
    expect(r.headers()["set-cookie"] ?? "").not.toContain("lk_admin");
  });
});

test.describe("ширины, доступность, кадры", () => {
  for (const w of WIDTHS) {
    test(`ширина ${w}: без горизонтальной прокрутки, всё в окне, кадр в отчёт`, async ({ page }, testInfo) => {
      await page.setViewportSize({ width: w, height: w <= 768 ? 800 : 900 });
      await openPerm(page);
      const over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      expect(over, "горизонтальная прокрутка, px").toBeLessThanOrEqual(0);
      for (const el of [phoneBox(page), codeBox(page), enterBtn(page), page.getByRole("button", { name: "Получить код в Телеграме" })]) {
        const b = await el.boundingBox();
        expect(b, "элемент виден").toBeTruthy();
        expect(b!.x).toBeGreaterThanOrEqual(0);
        expect(b!.x + b!.width).toBeLessThanOrEqual(w);
      }
      if (w === 375) {
        for (const el of [phoneBox(page), codeBox(page), enterBtn(page)]) expect((await el.boundingBox())!.height, "цель ≥ 44 px на телефоне").toBeGreaterThanOrEqual(44);
      }
      const shot = await page.screenshot({ fullPage: true });
      await fs.writeFile(testInfo.outputPath(`vhod-postoyannyj-${w}.png`), shot);
      await testInfo.attach(`vhod-postoyannyj-${w}`, { body: shot, contentType: "image/png" });
    });
  }

  test("подписи у полей и кнопок, порядок Tab, фокус виден", async ({ page }) => {
    await openPerm(page);
    await expect(phoneBox(page)).toBeVisible();        // поле находится по подписи «Телефон», а не по месту на странице
    await expect(codeBox(page)).toBeVisible();
    await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
    await phoneBox(page).focus();
    // порядок: телефон → код → глаз «показать код» (кнопка самого поля пароля) → «Войти» → «Получить код в Телеграме»
    const eye = page.getByRole("button", { name: /password visibility|показать/i });
    // контур фокуса = вид элемента или трёх его предков МЕНЯЕТСЯ при фокусе с клавиатуры (постоянная тень карточки за контур не считается)
    const sig = (l: Locator) => l.evaluate((e) => {
      const out: string[] = [];
      let el: Element | null = e;
      for (let k = 0; k < 4 && el; k += 1, el = el.parentElement) {
        const st = getComputedStyle(el);
        out.push(`${st.boxShadow}|${st.outlineStyle}|${st.outlineWidth}|${st.outlineColor}`);
      }
      return JSON.stringify(out);
    });
    for (const next of [codeBox(page), eye, enterBtn(page), page.getByRole("button", { name: "Получить код в Телеграме" })]) {
      const before = await sig(next);
      await page.keyboard.press("Tab");
      await expect(next).toBeFocused();
      const who = await next.evaluate((e) => e.getAttribute("aria-label") || e.textContent || e.tagName);
      // вид меняется не мгновенно (transition 100 мс + состояние фокуса ставит react-aria) — ждём до 2 с
      await expect.poll(() => sig(next), { message: `у «${who}» при фокусе с клавиатуры вид не меняется — контура нет`, timeout: 2000 }).not.toBe(before);
    }
  });

  // Найдено проверкой (не выдумка): у поля «Постоянный код» есть кнопка-глаз с английской подписью «Toggle password visibility» (components/base/input/input.tsx),
  // на русском экране читалка скажет её по-английски; в макете такой кнопки нет вовсе. test.fail = ожидаемое падение: покраснеет, когда подпись починят — тогда снять test.fail.
  test.fail("у всех кнопок русская подпись (читалка экрана)", async ({ page }) => {
    await openPerm(page);
    const names = await page.getByRole("button").evaluateAll((els) => els.map((e) => e.getAttribute("aria-label") ?? e.textContent ?? ""));
    for (const n of names) expect(n, "подпись кнопки русская").toMatch(/[А-Яа-яЁё]/);
  });

  test("Enter в поле отправляет форму так же, как кнопка", async ({ page }) => {
    await openPerm(page);
    await phoneBox(page).fill(PHONE);
    await codeBox(page).fill("1234");
    await codeBox(page).press("Enter");
    await expect(alertBox(page)).toHaveText("Код — это 6 цифр.");
  });
});

test.describe("подсказка «?»", () => {
  test.fixme("«?» у шапки раскрывает под ней «Постоянный код из 6 цифр вам выдали. Бот не нужен.» и закрывается Esc, повторным нажатием и нажатием вне", async ({ page }) => {
    // Причина: в форме входа (components/lk/LoginForm.tsx) кнопки «?» нет — подпись «Телефон и постоянный код из 6 цифр, который вам выдали. Бот не нужен.» стоит
    // сразу под заголовком. Кнопка «Подсказка» с data-tip из макета (состояние postoyannyj-podskazka) — работа типа Б этого состояния; когда она будет, снять fixme.
    await openPerm(page);
    const q = page.getByRole("button", { name: "Подсказка" });
    await q.click();
    await expect(q).toHaveAttribute("aria-expanded", "true");
    await expect(page.getByRole("tooltip")).toHaveText("Постоянный код из 6 цифр вам выдали. Бот не нужен.");
    await page.keyboard.press("Escape");
    await expect(page.getByRole("tooltip")).toHaveCount(0);
  });
});
