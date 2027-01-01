// Z3141 (план Астры №837, тип В, «Вход в Админ», состояние forma): независимая e2e-проверка уже работающего экрана /admin/vhod (форма «телефон → код в Телеграм»).
// Код экрана не меняется. Источник состояния — maket-vse/sverka-en-dannye/izvlecheno.json, ключ vhod → forma (сверено по тексту: «Вход в «Админ»», «Телефон»,
// «Получить код в Телеграме», «Войти постоянным кодом», «Вход для партнёров», «Нет доступа? …»). Расхождения экрана и макета — в конце файла.
// Сеть ответов формы (/admin/enter) подменяется на уровне браузера: выдуманных данных в базе нет, настоящих кодов никто не шлёт.
// Запуск (только Azure cpu1): bash ~/remlab-logs/na-azure pnpm exec playwright test e2e/lk/vhod/forma.spec.ts
import { expect, test, type Page } from "@playwright/test";

const URL_FORMA = "/admin/vhod";
const ENTER = "**/admin/enter";
const WIDTHS = [375, 768, 1600, 1920] as const;
const PHONE_OK = "+7 900 123-45-67";   // условный номер из подсказки поля, не настоящий человек

async function noHorizontalScroll(page: Page): Promise<void> {
  const { sw, cw } = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
  expect(sw, `горизонтальная прокрутка: ширина содержимого ${sw} > окна ${cw}`).toBeLessThanOrEqual(cw);
}

const h1 = (page: Page) => page.getByRole("heading", { level: 1 });
const phoneField = (page: Page) => page.getByLabel("Телефон");
const getCode = (page: Page) => page.getByRole("button", { name: "Получить код в Телеграме" });
// role=alert только внутри формы: у Next есть свой пустой служебный alert вне неё (объявитель переходов)
const alerts = (page: Page) => page.locator("form").getByRole("alert");
const alertText = (page: Page, text: string) => alerts(page).filter({ hasText: text });

test.describe("vhod forma · вид", () => {
  test("форма на месте: заголовок, пояснение, поле «Телефон», кнопка, ссылки, подсказка «Нет доступа?»", async ({ page }) => {
    const resp = await page.goto(URL_FORMA);
    expect(resp?.status()).toBe(200);
    await expect(page.getByText("RemLab Админ", { exact: true })).toBeVisible();
    await expect(h1(page)).toHaveText("Вход в «Админ»");
    await expect(page.getByText("пришлём код в Телеграм")).toBeVisible();
    await expect(phoneField(page)).toBeVisible();
    await expect(phoneField(page)).toHaveAttribute("placeholder", "+7 900 123-45-67");
    await expect(getCode(page)).toBeVisible();
    await expect(getCode(page)).toBeEnabled();
    await expect(page.getByRole("button", { name: "Войти постоянным кодом" })).toBeVisible();
    await expect(page.getByText(/^Нет доступа\?/)).toBeVisible();
    await expect(page.getByTestId("vhod-other")).toHaveText("Вход для партнёров");
    await expect(alerts(page)).toHaveCount(0);      // до нажатия ошибок на экране нет
  });

  for (const w of WIDTHS) {
    test(`${w}px: без горизонтальной прокрутки, форма целиком видна, кадр`, async ({ page }, testInfo) => {
      await page.setViewportSize({ width: w, height: 800 });
      await page.goto(URL_FORMA);
      await expect(getCode(page)).toBeInViewport();
      await expect(phoneField(page)).toBeInViewport();
      await noHorizontalScroll(page);
      await page.screenshot({ path: testInfo.outputPath(`forma-${w}.png`), fullPage: true });
    });
  }

  test("375px: цели нажатия не меньше 44 px (поле, главная кнопка, кнопка-ссылка, ссылка на вход партнёров)", async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 800 });
    await page.goto(URL_FORMA);
    const targets = [phoneField(page), getCode(page), page.getByRole("button", { name: "Войти постоянным кодом" }), page.getByTestId("vhod-other")];
    for (const t of targets) {
      const box = await t.boundingBox();
      expect(box, "элемент виден").not.toBeNull();
      expect(box!.height, `высота ${Math.round(box!.height)} px`).toBeGreaterThanOrEqual(43.5);
    }
  });
});

test.describe("vhod forma · действия", () => {
  test("пустой телефон: «Введите номер телефона.», запрос в сеть не уходит", async ({ page }) => {
    let calls = 0;
    await page.route(ENTER, (r) => { calls++; return r.abort(); });
    await page.goto(URL_FORMA);
    await getCode(page).click();
    await expect(alertText(page, "Введите номер телефона.")).toBeVisible();
    expect(calls).toBe(0);
  });

  test("кривой номер: подсказка «вида +7 900 123-45-67»; правка поля гасит ошибку", async ({ page }) => {
    let calls = 0;
    await page.route(ENTER, (r) => { calls++; return r.abort(); });
    await page.goto(URL_FORMA);
    await phoneField(page).fill("123");
    await getCode(page).click();
    await expect(alertText(page, "Проверьте номер: он должен быть вида +7 900 123-45-67.")).toBeVisible();
    expect(calls).toBe(0);
    await phoneField(page).fill("+7 900 123");
    await expect(alerts(page)).toHaveCount(0);
  });

  test("верный номер: уходит один запрос {action:request, phone}, ответ «код ушёл» ведёт на шаг «Введите код из Телеграма»", async ({ page }) => {
    const bodies: unknown[] = [];
    await page.route(ENTER, async (r) => {
      bodies.push(r.request().postDataJSON());
      await r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ state: "sent" }) });
    });
    await page.goto(URL_FORMA);
    await phoneField(page).fill(PHONE_OK);
    await getCode(page).click();
    await expect(h1(page)).toHaveText("Введите код из Телеграма");
    expect(bodies).toEqual([{ action: "request", phone: PHONE_OK }]);
    await expect(page.getByRole("button", { name: "Изменить номер" })).toBeVisible();
    await page.getByRole("button", { name: "Изменить номер" }).click();
    await expect(h1(page)).toHaveText("Вход в «Админ»");      // назад на форму
  });

  test("ответ «нужен бот» ведёт на шаг «Подключите Телеграм-бота»", async ({ page }) => {
    await page.route(ENTER, (r) => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ state: "need_bot" }) }));
    await page.goto(URL_FORMA);
    await phoneField(page).fill(PHONE_OK);
    await getCode(page).click();
    await expect(h1(page)).toHaveText("Подключите Телеграм-бота");
  });

  test("сбой сервера (500): «Не получилось. Попробуйте ещё раз.», кнопка снова доступна, шаг не сменился", async ({ page }) => {
    await page.route(ENTER, (r) => r.fulfill({ status: 500, contentType: "application/json", body: "{}" }));
    await page.goto(URL_FORMA);
    await phoneField(page).fill(PHONE_OK);
    await getCode(page).click();
    await expect(alertText(page, "Не получилось. Попробуйте ещё раз.")).toBeVisible();
    await expect(getCode(page)).toBeEnabled();
    await expect(h1(page)).toHaveText("Вход в «Админ»");
  });

  test("обрыв сети: та же строка ошибки, форма остаётся", async ({ page }) => {
    await page.route(ENTER, (r) => r.abort("failed"));
    await page.goto(URL_FORMA);
    await phoneField(page).fill(PHONE_OK);
    await getCode(page).click();
    await expect(alertText(page, "Не получилось. Попробуйте ещё раз.")).toBeVisible();
    await expect(h1(page)).toHaveText("Вход в «Админ»");
  });

  test("слишком много попыток (429): плашка «Слишком много попыток. Вход откроется в …», кнопка закрыта", async ({ page }) => {
    await page.route(ENTER, (r) => r.fulfill({ status: 429, contentType: "application/json", body: JSON.stringify({ error: "rate", retryAfterSec: 120 }) }));
    await page.goto(URL_FORMA);
    await phoneField(page).fill(PHONE_OK);
    await getCode(page).click();
    await expect(alertText(page, "Слишком много попыток. Вход откроется в")).toBeVisible();
    await expect(getCode(page)).toBeDisabled();
  });

  test("«Войти постоянным кодом» открывает шаг с полем «Постоянный код» (скрытый ввод), «Получить код в Телеграме» возвращает на форму", async ({ page }) => {
    await page.goto(URL_FORMA);
    await page.getByRole("button", { name: "Войти постоянным кодом" }).click();
    await expect(h1(page)).toHaveText("Вход постоянным кодом");
    await expect(page.getByLabel("Постоянный код")).toHaveAttribute("type", "password");
    await page.getByRole("button", { name: "Получить код в Телеграме" }).click();
    await expect(h1(page)).toHaveText("Вход в «Админ»");
  });

  test("«Вход для партнёров» ведёт на /lk/vhod", async ({ page }) => {
    await page.goto(URL_FORMA);
    await expect(page.getByTestId("vhod-other")).toHaveAttribute("href", "/lk/vhod");
    await page.getByTestId("vhod-other").click();
    await page.waitForURL("**/lk/vhod");
    expect(new URL(page.url()).pathname).toBe("/lk/vhod");
  });
});

test.describe("vhod forma · права", () => {
  test("без входа форма открыта всем (не 404 и не уход на «Партнёры»)", async ({ page }) => {
    await page.goto(URL_FORMA);
    expect(new URL(page.url()).pathname).toBe("/admin/vhod");
    await expect(h1(page)).toHaveText("Вход в «Админ»");
  });

  test("внутренний раздел без входа закрыт: /admin/partners — 404, форму не показывает (раздел не выдаёт, что он есть)", async ({ page }) => {
    const resp = await page.goto("/admin/partners");
    expect(resp?.status()).toBe(404);
    await expect(page.getByLabel("Телефон")).toHaveCount(0);
  });

  test("поддельная cookie lk_admin не пускает: форма на месте, на «Партнёры» не уводит", async ({ page, baseURL }) => {
    await page.context().addCookies([{ name: "lk_admin", value: `${Date.now() + 3_600_000}.${"0".repeat(64)}`, url: baseURL ?? "http://127.0.0.1:3000" }]);
    await page.goto(URL_FORMA);
    expect(new URL(page.url()).pathname).toBe("/admin/vhod");
    await expect(h1(page)).toHaveText("Вход в «Админ»");
    const resp = await page.goto("/admin/partners");
    expect(resp?.status()).toBe(404);
  });

  test("вошедший администратор со своей cookie уходит с формы на «Партнёры»", async ({ page, baseURL }) => {
    test.fixme(!process.env.TEST_DATABASE_URL || !process.env.TRIAL_OWN_KEY, "настоящая cookie проверяется по списку отозванных входов в базе (adminTokenLive → admin_revoked_sessions) и подписывается ключом TRIAL_OWN_KEY (≥ 32 знаков): нужны пустая тестовая база и тестовый ключ у сервера и у теста; без них cookie не пройдёт — выдуманных входов не делаем");
    const { signAdminToken } = await import("@/lib/admin/session");
    const token = signAdminToken(Date.now());
    expect(token, "ключ TRIAL_OWN_KEY ≥ 32 знаков").not.toBeNull();
    await page.context().addCookies([{ name: "lk_admin", value: token!, url: baseURL ?? "http://127.0.0.1:3000" }]);
    await page.goto(URL_FORMA);
    await page.waitForURL("**/admin/partners");
  });
});

test.describe("vhod forma · доступность", () => {
  test("у поля есть подпись «Телефон», тип tel, подсказка автозаполнения, поле в фокусе сразу после загрузки", async ({ page }) => {
    await page.goto(URL_FORMA);
    const f = phoneField(page);
    await expect(f).toHaveAttribute("type", "tel");
    await expect(f).toHaveAttribute("autocomplete", "tel");
    await expect(f).toHaveAttribute("inputmode", "tel");
    await expect(f).toBeFocused();
  });

  test("у всех кнопок и ссылок есть читаемое имя, заголовок один и первого уровня", async ({ page }) => {
    await page.goto(URL_FORMA);
    await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
    const names = await page.getByRole("button").evaluateAll((els) => els.map((e) => (e.getAttribute("aria-label") ?? e.textContent ?? "").trim()));
    expect(names.length).toBeGreaterThanOrEqual(2);
    for (const n of names) expect(n.length, JSON.stringify(names)).toBeGreaterThan(0);
    const links = await page.getByRole("link").evaluateAll((els) => els.map((e) => (e.getAttribute("aria-label") ?? e.textContent ?? "").trim()));
    for (const n of links) expect(n.length, JSON.stringify(links)).toBeGreaterThan(0);
  });

  test("Tab идёт по порядку экрана: телефон → «Получить код» → «Войти постоянным кодом» → «Вход для партнёров»; Enter в поле отправляет форму", async ({ page }) => {
    await page.goto(URL_FORMA);
    await expect(phoneField(page)).toBeFocused();
    const order: string[] = [];
    for (let i = 0; i < 3; i++) {
      await page.keyboard.press("Tab");
      order.push(await page.evaluate(() => (document.activeElement?.textContent ?? "").trim()));
    }
    expect(order).toEqual(["Получить код в Телеграме", "Войти постоянным кодом", "Вход для партнёров"]);
    await phoneField(page).focus();
    await page.keyboard.press("Enter");
    await expect(alertText(page, "Введите номер телефона.")).toBeVisible();      // Enter = нажать «Получить код»
  });

  test("ошибка объявляется как alert и привязана к экрану: после неё поле помечено как неверное", async ({ page }) => {
    await page.goto(URL_FORMA);
    await getCode(page).click();
    await expect(alerts(page)).toHaveCount(1);
    await expect(phoneField(page)).toHaveAttribute("aria-invalid", "true");
  });
});

// Расхождения экрана с макетом (не поломки этого файла; код экрана по заданию не менялся):
//  • макет: «Пришлём код в Телеграм» (коротко), экран: «Введите номер телефона администратора — пришлём код в Телеграм. Ключ и пароль не нужны.»;
//  • макет: «Нет доступа? Попросите подключить ваш телефон.», экран: «Нет доступа? Попросите, чтобы вам подключили телефон.»;
//  • макет: подсказка «?» у поля («Номер телефона администратора. Код придёт в Телеграм-бота. Пароль не нужен.»), на экране такой кнопки нет.
