import { expect, test, type Page, type Route } from "@playwright/test";

// Z3149 (план Астры №849, тип В, «Вход в Админ», состояние kod-podskazka): независимая e2e-проверка уже работающего экрана `/admin/vhod`, шаг «код из Телеграма».
// Состояния — по maket-vse/sverka-en-dannye/izvlecheno.json (ключ vhod, kod-podskazka). Код экрана не менялся.
// Как получено состояние без выдуманных данных в базе: ответ `/admin/enter` (действие request → `{state:"sent"}`) подменяется на уровне браузера (page.route),
// сервер и база не трогаются; телефон — тот образец вида, что показан в самом поле («+7 900 123-45-67»). Настоящего бота, кодов и входа администратора здесь нет.
// Запуск только на Azure cpu1: bash ~/remlab-logs/na-azure pnpm exec playwright test e2e/lk/vhod/kod-podskazka.spec.ts (свой порт E2E_PORT).

const PHONE = "+7 900 123-45-67";
const HEAD = "Введите код из Телеграма";
const CODE_LABEL = "Код из Телеграма или постоянный код";

type EnterBody = { action?: string; phone?: string; code?: string; kind?: string };
type Answer = { status: number; json: unknown };

/** Подмена ответов `/admin/enter`; возвращает список пойманных тел запросов. Без ответа на действие — запрос обрывается (тест упадёт, а не уйдёт на сервер). */
async function stubEnter(page: Page, answers: { request?: Answer; verify?: Answer }): Promise<EnterBody[]> {
  const seen: EnterBody[] = [];
  await page.route("**/admin/enter", async (route: Route) => {
    if (route.request().method() !== "POST") return route.continue();
    const body = route.request().postDataJSON() as EnterBody;
    seen.push(body);
    const a = body.action === "verify" ? answers.verify : answers.request;
    if (!a) return route.abort();
    await route.fulfill({ status: a.status, contentType: "application/json", body: JSON.stringify(a.json) });
  });
  return seen;
}

const SENT: Answer = { status: 200, json: { state: "sent" } };

/** Открыть вход, ввести телефон, нажать «Получить код» — оказаться на шаге кода. */
async function toCodeStep(page: Page): Promise<void> {
  await page.goto("/admin/vhod", { waitUntil: "networkidle" });
  await page.getByLabel("Телефон").fill(PHONE);
  await page.getByRole("button", { name: "Получить код в Телеграме" }).click();
  await expect(page.getByRole("heading", { level: 1, name: HEAD })).toBeVisible();
}

const codeField = (page: Page) => page.getByLabel(CODE_LABEL);
/** Замечание формы. Второй `role=alert` на странице — служебный «объявитель маршрута» самого Next (id __next-route-announcer__), он не наш. */
const alertOf = (page: Page) => page.locator('form [role="alert"]');

test.describe("Z3149: «Вход в Админ» — состояние kod-podskazka (шаг кода из Телеграма)", () => {
  test("действие: «Получить код» уводит на шаг кода; в запросе — действие request и телефон; видны текст-подсказка, кнопки, таймер", async ({ page }) => {
    const seen = await stubEnter(page, { request: SENT });
    await toCodeStep(page);
    expect(seen).toHaveLength(1);
    expect(seen[0]!.action).toBe("request");
    expect((seen[0]!.phone ?? "").replace(/\D/g, "")).toBe("79001234567");
    await expect(page.getByText("RemLab Админ", { exact: true })).toBeVisible();
    const lead = page.locator("form p").first();
    await expect(lead).toContainText("Мы отправили код в Телеграм");
    await expect(lead).toContainText(PHONE);
    await expect(lead).toContainText("Он действует 10 минут и сработает один раз.");
    await expect(lead).toContainText("Не пришёл? Откройте бота: код и кнопка входа уже ждут в чате.");
    await expect(lead).toContainText("В это же поле подходит и постоянный код.");
    for (const name of ["Войти", "Изменить номер", "Войти постоянным кодом"]) await expect(page.getByRole("button", { name, exact: true })).toBeVisible();
    await expect(page.getByRole("status")).toContainText(/Отправить код ещё раз можно через \d+\s*с/);
    await expect(page.getByRole("navigation")).toHaveCount(0);   // вход лежит вне рамки кабинета
  });

  test("таймер «ещё раз»: стартует не выше 60 с и идёт вниз", async ({ page }) => {
    await stubEnter(page, { request: SENT });
    await toCodeStep(page);
    const sec = async () => Number(/через (\d+)/.exec((await page.getByRole("status").textContent()) ?? "")?.[1]);
    const a = await sec();
    expect(a).toBeGreaterThan(0);
    expect(a).toBeLessThanOrEqual(60);
    await page.waitForTimeout(2300);
    const b = await sec();
    expect(b).toBeLessThan(a);
  });

  test("действие: пустой код и код короче 6 цифр — понятные замечания (role=alert), на сервер ничего не уходит", async ({ page }) => {
    const seen = await stubEnter(page, { request: SENT });
    await toCodeStep(page);
    await page.getByRole("button", { name: "Войти", exact: true }).click();
    await expect(alertOf(page)).toHaveText("Введите 6 цифр кода.");
    await codeField(page).fill("12345");
    await expect(alertOf(page)).toHaveCount(0);   // печатать — значит убрать замечание
    await codeField(page).press("Enter");
    await expect(alertOf(page)).toHaveText("Код — это 6 цифр.");
    expect(seen.filter((b) => b.action === "verify")).toHaveLength(0);
  });

  test("действие: неверный код — «Неверный код…», поле помечено ошибкой, остаёмся на шаге; в запросе kind=tg", async ({ page }) => {
    const seen = await stubEnter(page, { request: SENT, verify: { status: 401, json: { error: "bad" } } });
    await toCodeStep(page);
    await codeField(page).fill("123456");   // на 6-й цифре вход сам
    await expect(alertOf(page)).toHaveText("Неверный код. Проверьте код из бота или введите постоянный код.");
    await expect(codeField(page)).toHaveAttribute("aria-invalid", "true");
    await expect(page.getByRole("heading", { level: 1, name: HEAD })).toBeVisible();
    const v = seen.filter((b) => b.action === "verify");
    expect(v).toHaveLength(1);
    expect(v[0]).toMatchObject({ action: "verify", code: "123456", kind: "tg" });
  });

  test("действие: «Изменить номер» — назад к телефону, номер сохранён, шаг входа снова «Вход в «Админ»»", async ({ page }) => {
    await stubEnter(page, { request: SENT });
    await toCodeStep(page);
    await page.getByRole("button", { name: "Изменить номер" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Вход в «Админ»" })).toBeVisible();
    await expect(page.getByLabel("Телефон")).toHaveValue(PHONE);
  });

  test("действие: «Войти постоянным кодом» — форма постоянного кода, телефон на месте", async ({ page }) => {
    await stubEnter(page, { request: SENT });
    await toCodeStep(page);
    await page.getByRole("button", { name: "Войти постоянным кодом" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Вход постоянным кодом" })).toBeVisible();
    await expect(page.getByLabel("Телефон")).toHaveValue(PHONE);
    await expect(page.getByLabel("Постоянный код")).toBeVisible();
  });

  test("права: без входа форма открыта, страница закрыта от поиска; чужая cookie форму не обходит; разделы «Админ» без входа — «нет такой страницы»", async ({ page, request, baseURL }) => {
    const r = await page.goto("/admin/vhod", { waitUntil: "networkidle" });
    expect(r?.status()).toBe(200);
    await expect(page).toHaveTitle("RemLab Админ · Вход");
    expect(await page.locator('meta[name="robots"]').getAttribute("content")).toMatch(/noindex/);
    await page.context().addCookies([{ name: "lk_admin", value: "1234567890123.forged", url: baseURL! }]);
    await page.goto("/admin/vhod", { waitUntil: "networkidle" });
    expect(new URL(page.url()).pathname).toBe("/admin/vhod");
    await expect(page.getByRole("heading", { level: 1, name: "Вход в «Админ»" })).toBeVisible();
    const partners = await request.get("/admin/partners", { maxRedirects: 0 });
    expect(partners.status()).toBe(404);
  });

  test("права: ручка входа не принимает чужой источник запроса (403) и кривой телефон (400); лишнего не выдаёт", async ({ request, baseURL }) => {
    const evil = await request.post("/admin/enter", { headers: { "content-type": "application/json", origin: "https://evil.example" }, data: { action: "request", phone: PHONE } });
    expect(evil.status()).toBe(403);
    expect(await evil.text()).not.toContain("sent");
    const bad = await request.post("/admin/enter", { headers: { "content-type": "application/json", origin: baseURL! }, data: { action: "request", phone: "12" } });
    expect(bad.status()).toBe(400);
    expect(await bad.json()).toEqual({ error: "bad_phone" });
  });

  test.fixme("права: вошедший администратор со страницы входа уходит в «Партнёры» — нужна тестовая база с таблицей admin_revoked_sessions и настоящая cookie входа; на пустой базе вход «по сбою базы» считается отозванным, а заводить администратора и код в базе — выдуманные данные", async () => {
    // Что проверить, когда будет тестовая база с отдельным администратором: cookie lk_admin от /admin/enter → GET /admin/vhod → редирект на /admin/partners.
  });

  test.fixme("подсказка «?» у кода: в макете кнопка «Подсказка» раскрывает окошко «Код действует 10 минут…»; в работающем экране кнопки нет — то же пояснение всегда выведено текстом под заголовком (проверено выше) — расхождение макета и кода, решать владельцу/дизайнеру, а не тесту", async ({ page }) => {
    await stubEnter(page, { request: SENT });
    await toCodeStep(page);
    await expect(page.getByRole("button", { name: "Подсказка" })).toBeVisible();
  });

  const WIDTHS = [
    { w: 375, h: 812 },
    { w: 768, h: 1024 },
    { w: 1600, h: 900 },
    { w: 1920, h: 1080 },
  ] as const;
  for (const { w, h } of WIDTHS) {
    test(`ширина ${w}: нет горизонтальной прокрутки, карточка и кнопки целиком в окне; кадр — в отчёт`, async ({ page }, testInfo) => {
      await page.setViewportSize({ width: w, height: h });
      await stubEnter(page, { request: SENT });
      await toCodeStep(page);
      const m = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth, bw: document.body.scrollWidth }));
      expect(m.sw, `scrollWidth ${m.sw} > clientWidth ${m.cw}`).toBeLessThanOrEqual(m.cw);
      expect(m.bw).toBeLessThanOrEqual(m.cw);
      const form = await page.locator("form").boundingBox();
      expect(form).not.toBeNull();
      expect(form!.x).toBeGreaterThanOrEqual(0);
      expect(form!.x + form!.width).toBeLessThanOrEqual(w);
      for (const name of ["Войти", "Изменить номер", "Войти постоянным кодом"]) {
        const b = await page.getByRole("button", { name, exact: true }).boundingBox();
        expect(b, name).not.toBeNull();
        expect(b!.x, name).toBeGreaterThanOrEqual(0);
        expect(b!.x + b!.width, name).toBeLessThanOrEqual(w);
      }
      const shot = testInfo.outputPath(`admin-vhod-kod-${w}.png`);
      await page.screenshot({ path: shot, fullPage: true });
      await testInfo.attach(`admin-vhod-kod-${w}`, { path: shot, contentType: "image/png" });
    });
  }

  test("доступность: фокус сам в поле кода, у поля есть подпись, у всех кнопок и ссылок есть название, Tab идёт по порядку", async ({ page }) => {
    await stubEnter(page, { request: SENT });
    await toCodeStep(page);
    await expect(codeField(page)).toBeFocused();
    await expect(codeField(page)).toHaveAttribute("inputmode", "numeric");
    await expect(codeField(page)).toHaveAttribute("autocomplete", "one-time-code");
    const all = await page.locator("button:visible, a[href]:visible").count();
    const named = (await page.getByRole("button", { name: /\S/ }).count()) + (await page.getByRole("link", { name: /\S/ }).count());
    expect(all).toBeGreaterThan(0);
    expect(named, "у каждой кнопки и ссылки есть название").toBe(all);
    const order: string[] = [];
    for (let i = 0; i < 3; i++) {
      await page.keyboard.press("Tab");
      order.push(await page.evaluate(() => (document.activeElement?.textContent ?? "").trim()));
    }
    expect(order).toEqual(["Войти", "Изменить номер", "Войти постоянным кодом"]);
    await page.keyboard.press("Enter");   // на «Войти постоянным кодом» — клавиатурой
    await expect(page.getByRole("heading", { level: 1, name: "Вход постоянным кодом" })).toBeVisible();
  });
});
