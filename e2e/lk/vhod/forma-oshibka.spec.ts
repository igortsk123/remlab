import { expect as baseExpect, test, type Page, type TestInfo } from "@playwright/test";

// Z3905: на холодном старте сервера (первый заход сразу после сборки, загруженная cpu1) первый запрос к странице идёт долго — ожидания 5 с по умолчанию краснели сами по себе.
// Запас по времени на ожидания и тест; плюс один прогрев страницы входа до всех проверок (beforeAll), чтобы холодный старт не достался первой проверке.
const expect = baseExpect.configure({ timeout: 15_000 });
test.setTimeout(60_000);

// Z3145 (план Астры, задача 843, тип В): независимая e2e-проверка УЖЕ РАБОТАЮЩЕГО экрана «Вход в Админ», состояние «Форма: номер не подходит» (макет vhod, forma-oshibka).
// Код экрана не трогаем (app/admin/vhod/page.tsx, components/lk/LoginForm.tsx). Надписи — с настоящего экрана; что в макете есть, а на экране нет, — test.fixme с причиной (в конце файла).
// Состояние получаем без выдуманных данных и без запросов к серверу: нажать «Получить код в Телеграме» с неполным номером — ошибку показывает сама форма до отправки.
// Номер «+7 900 123-4» — образец из макета («Макет · данные условные»), не настоящий человек.
// Запуск — только на cpu1: REMLAB_OKNO=p13 bash ~/remlab-logs/na-azure pnpm exec playwright test e2e/lk/vhod/forma-oshibka.spec.ts (свой порт: E2E_PORT).

const URL_VHOD = "/admin/vhod";
const NOMER_NEPOLNYJ = "+7 900 123-4";
const OSHIBKA_NOMER = "Проверьте номер: он должен быть вида +7 900 123-45-67.";
const OSHIBKA_PUSTO = "Введите номер телефона.";
const KNOPKA = "Получить код в Телеграме";
const SHIRINY = [375, 768, 1600, 1920] as const;

async function otkryt(page: Page) {
  const r = await page.goto(URL_VHOD, { waitUntil: "networkidle", timeout: 45_000 });
  expect(r?.status(), "страница входа отвечает 200").toBe(200);
  await expect(page.getByRole("heading", { level: 1, name: "Вход в «Админ»" })).toBeVisible();
  // форма готова: поле и кнопка на месте и страница догрузилась (без этого первый клик бывает раньше, чем форма ожила)
  await expect(page.getByLabel("Телефон")).toBeVisible();
  await expect(page.getByRole("button", { name: KNOPKA })).toBeEnabled();
  await page.waitForLoadState("load");
}

/** Прогрев: страница входа отвечает 200 (до 60 с, повтор раз в секунду) — холодный сервер просыпается здесь, а не на первой проверке. */
test.beforeAll(async () => {
  test.setTimeout(90_000);
  const baza = `http://127.0.0.1:${Number(process.env.E2E_PORT) || 3000}`;      // тот же порт, что в playwright.config.ts
  const konec = Date.now() + 60_000;
  let status = 0;
  while (Date.now() < konec) {
    try {
      status = (await fetch(baza + URL_VHOD, { signal: AbortSignal.timeout(15_000) })).status;
      if (status === 200) return;
    } catch {
      status = 0;
    }
    await new Promise((res) => setTimeout(res, 1000));
  }
  throw new Error(`страница входа не ответила 200 за 60 с прогрева (последний статус ${status})`);
});

/** Состояние «номер не подходит»: вписать неполный номер и нажать кнопку. Возвращает список запросов к серверу, ушедших за это время. */
async function sdelatOshibku(page: Page, nomer: string = NOMER_NEPOLNYJ): Promise<string[]> {
  const zaprosy: string[] = [];
  page.on("request", (q) => {
    if (q.method() !== "GET") zaprosy.push(`${q.method()} ${new URL(q.url()).pathname}`);
  });
  const pole = page.getByLabel("Телефон");
  await pole.fill(nomer);
  await page.getByRole("button", { name: KNOPKA }).click();
  return zaprosy;
}

async function kadr(page: Page, testInfo: TestInfo, shirina: number) {
  const put = testInfo.outputPath(`vhod-forma-oshibka-${shirina}.png`);
  await page.screenshot({ path: put, fullPage: true });
  await testInfo.attach(`vhod-forma-oshibka-${shirina}`, { path: put, contentType: "image/png" });
}

test.describe("Вход в Админ · форма, номер не подходит (vhod/forma-oshibka)", () => {
  test("действие: неполный номер + «Получить код в Телеграме» — сообщение как в макете, поле помечено, на сервер ничего не уходит", async ({ page }) => {
    await otkryt(page);
    const zaprosy = await sdelatOshibku(page);
    const soobshchenie = page.getByRole("alert").filter({ hasText: OSHIBKA_NOMER });
    await expect(soobshchenie).toBeVisible();
    await expect(soobshchenie).toHaveText(OSHIBKA_NOMER);
    const pole = page.getByLabel("Телефон");
    await expect(pole).toHaveAttribute("aria-invalid", "true");
    await expect(pole).toHaveValue(NOMER_NEPOLNYJ);
    // остались на том же экране: заголовок, кнопка, «Войти постоянным кодом»
    await expect(page.getByRole("heading", { level: 1, name: "Вход в «Админ»" })).toBeVisible();
    await expect(page.getByRole("button", { name: KNOPKA })).toBeEnabled();
    await expect(page.getByRole("button", { name: "Войти постоянным кодом" })).toBeVisible();
    expect(new URL(page.url()).pathname).toBe(URL_VHOD);
    expect(zaprosy, "ошибку показывает сама форма, запросов на отправку кода нет").toEqual([]);
  });

  test("действие: пустое поле — своя подсказка «Введите номер телефона.»; ошибка уходит, когда начали печатать", async ({ page }) => {
    await otkryt(page);
    await page.getByRole("button", { name: KNOPKA }).click();
    await expect(page.getByRole("alert").filter({ hasText: OSHIBKA_PUSTO })).toBeVisible();
    await expect(page.getByLabel("Телефон")).toHaveAttribute("aria-invalid", "true");
    await page.getByLabel("Телефон").fill("+7");
    await expect(page.getByRole("alert").filter({ hasText: OSHIBKA_PUSTO })).toHaveCount(0);
    await expect(page.getByLabel("Телефон")).not.toHaveAttribute("aria-invalid", "true");
  });

  test("действие: ошибка повторяется при повторном нажатии и не размножается (одно сообщение)", async ({ page }) => {
    await otkryt(page);
    await sdelatOshibku(page);
    await page.getByRole("button", { name: KNOPKA }).click();
    await page.getByRole("button", { name: KNOPKA }).click();
    await expect(page.getByRole("alert").filter({ hasText: OSHIBKA_NOMER })).toHaveCount(1);
  });

  test("права: без входа экран открыт всем (200, закрыт от поисковиков); поддельная кука владельца не пускает дальше формы", async ({ page, context, baseURL }) => {
    const r = await page.goto(URL_VHOD, { waitUntil: "networkidle" });
    expect(r?.status()).toBe(200);
    await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", /noindex/);
    await context.addCookies([{ name: "lk_admin", value: "nevernyj-kod", url: baseURL! }]);
    await page.goto(URL_VHOD, { waitUntil: "networkidle" });
    expect(new URL(page.url()).pathname, "неверная кука не открывает «Партнёры»").toBe(URL_VHOD);
    await expect(page.getByLabel("Телефон")).toBeVisible();
    const zakryto = await page.request.get("/admin/partners", { maxRedirects: 0 });
    expect(zakryto.status(), "раздел «Партнёры» без входа — 404, а не форма").toBe(404);
  });

  for (const w of SHIRINY) {
    test(`ширина ${w}: состояние с ошибкой без горизонтальной прокрутки, всё видно, кадр в отчёт`, async ({ page }, testInfo) => {
      await page.setViewportSize({ width: w, height: w <= 768 ? 900 : 1000 });
      await otkryt(page);
      await sdelatOshibku(page);
      await expect(page.getByRole("alert").filter({ hasText: OSHIBKA_NOMER })).toBeVisible();
      const m = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth, inner: window.innerWidth }));
      expect(m.scroll, `scrollWidth ${m.scroll} при окне ${m.inner}`).toBeLessThanOrEqual(m.client);
      for (const el of [page.getByLabel("Телефон"), page.getByRole("button", { name: KNOPKA }), page.getByRole("alert").filter({ hasText: OSHIBKA_NOMER })]) {
        const b = await el.boundingBox();
        expect(b, "элемент виден на экране").not.toBeNull();
        expect(b!.x, "не выходит за левый край").toBeGreaterThanOrEqual(0);
        expect(b!.x + b!.width, "не выходит за правый край").toBeLessThanOrEqual(m.client + 0.5);
      }
      if (w <= 640) {
        // правило цели 44 px — только на телефоне (≤ 640 px), см. components/base/celi44.ts; на 768 поле 40 px — так задумано
        const knopka = await page.getByRole("button", { name: KNOPKA }).boundingBox();
        expect(knopka!.height, "кнопка на телефоне не ниже 44 px").toBeGreaterThanOrEqual(44);
        const pole = await page.getByLabel("Телефон").boundingBox();
        expect(pole!.height, "поле на телефоне не ниже 44 px").toBeGreaterThanOrEqual(44);
      }
      await kadr(page, testInfo, w);
    });
  }

  test("доступность: у поля и кнопок есть подписи, фокус стоит в поле и идёт по порядку, ошибка объявляется (role=alert)", async ({ page }) => {
    await otkryt(page);
    const pole = page.getByLabel("Телефон");
    await expect(pole, "поле «Телефон» найдено по подписи").toHaveCount(1);
    await expect(pole).toHaveAttribute("type", "tel");
    await expect(pole).toBeFocused();
    for (const imya of [KNOPKA, "Войти постоянным кодом"]) {
      await expect(page.getByRole("button", { name: imya }), `кнопка «${imya}» имеет подпись`).toHaveCount(1);
    }
    await expect(page.getByRole("link", { name: "Вход для партнёров" })).toHaveAttribute("href", "/lk/vhod");
    // по Tab из поля — на кнопку «Получить код в Телеграме»
    await page.keyboard.press("Tab");
    await expect(page.getByRole("button", { name: KNOPKA })).toBeFocused();
    // Enter на кнопке даёт ту же ошибку (пустое поле), фокус остаётся на кнопке
    await page.keyboard.press("Enter");
    await expect(page.getByRole("alert").filter({ hasText: OSHIBKA_PUSTO })).toBeVisible();
    await expect(page.getByRole("button", { name: KNOPKA })).toBeFocused();
    // фокус виден: у сфокусированной кнопки есть контур или тень-обводка
    const vidnyj = await page.getByRole("button", { name: KNOPKA }).evaluate((e) => {
      const s = getComputedStyle(e);
      return (s.outlineStyle !== "none" && parseFloat(s.outlineWidth) > 0) || (s.boxShadow !== "none" && s.boxShadow !== "");
    });
    expect(vidnyj, "у кнопки в фокусе виден контур").toBe(true);
    // с клавиатуры: из поля по Tab проходим весь экран — фокус идёт по порядку и ни разу не уходит на <body>
    await pole.focus();
    const poryadok: string[] = [];
    for (let i = 0; i < 4; i++) {
      await page.keyboard.press("Tab");
      poryadok.push(await page.evaluate(() => (document.activeElement?.textContent ?? "").trim() || document.activeElement?.tagName || ""));
    }
    expect(poryadok, "порядок фокуса: кнопка, «Войти постоянным кодом», «Вход для партнёров»").toEqual([KNOPKA, "Войти постоянным кодом", "Вход для партнёров", expect.any(String)]);
    expect(poryadok.slice(0, 3)).not.toContain("BODY");
  });

  // В макете (vozdukh/vhod, состояние forma-oshibka) есть то, чего на работающем экране нет. Без выдумывания — фиксируем расхождение для ведущего/директора.
  test.fixme("макет: подсказка «?» у заголовка (data-tip «Номер телефона администратора. Код придёт в Телеграм-бота. Пароль не нужен.», aria-label «Подсказка») — на работающем экране кнопки нет", async ({ page }) => {
    await otkryt(page);
    await expect(page.getByRole("button", { name: "Подсказка" })).toBeVisible();
  });

  test.fixme("макет: подзаголовок «Пришлём код в Телеграм» и строка «Нет доступа? Попросите подключить ваш телефон.» — на экране тексты другие («Введите номер телефона администратора — пришлём код в Телеграм. Ключ и пароль не нужны.», «Попросите, чтобы вам подключили телефон.»)", async ({ page }) => {
    await otkryt(page);
    await expect(page.getByText("Пришлём код в Телеграм", { exact: true })).toBeVisible();
    await expect(page.getByText("Нет доступа? Попросите подключить ваш телефон.")).toBeVisible();
  });

  test.fixme("права: вошедший владелец с настоящей сессией уходит на «Партнёры» — нужен ключ подписи сессии и запись о выдаче в базе; без них проверка потребовала бы выдуманных данных", async ({ page }) => {
    await page.goto(URL_VHOD);
    await expect(page).toHaveURL(/\/admin\/partners$/);
  });
});
