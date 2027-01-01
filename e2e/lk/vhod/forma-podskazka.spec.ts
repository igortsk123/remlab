import { expect, test, type Page, type TestInfo } from "@playwright/test";

// Z3143 (план Астры № 840, тип В): независимая e2e-проверка экрана «Вход в Админ» (/admin/vhod), состояние «forma-podskazka»
// (макет maket-vse/sverka-en-dannye/izvlecheno.json, ключ vhod): форма «телефон → код в Телеграм» с раскрытой подсказкой у поля.
// Код экрана не меняется. Данные не выдуманы: форма без входа читает только свой текст и ничего не отправляет.
// Сессию администратора и ответы бота получить без настоящего ключа нельзя — эти проверки помечены test.fixme с причиной.

const SHIRINY = [375, 768, 1600, 1920] as const;
const ADMIN_VHOD = "/admin/vhod";
// Текст подсказки из макета (состояние forma-podskazka).
const PODSKAZKA_MAKETA = "Номер телефона администратора. Код придёт в Телеграм-бота. Пароль не нужен.";

/** Кадр в папку отчёта этого прогона (`test-results/…`) и во вложения отчёта. */
async function kadr(page: Page, testInfo: TestInfo, name: string) {
  const path = testInfo.outputPath(`${name}.png`);
  await page.screenshot({ path });
  await testInfo.attach(name, { path, contentType: "image/png" });
}

async function otkryt(page: Page, width: number) {
  await page.setViewportSize({ width, height: width < 700 ? 667 : 900 });
  const r = await page.goto(ADMIN_VHOD, { waitUntil: "networkidle" });
  expect(r?.status(), "страница входа открывается без сессии").toBe(200);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
}

test.describe("Вход в Админ · форма с подсказкой", () => {
  test("действия: форма показывает телефон и три пути — код, постоянный код, вход для партнёров", async ({ page }, testInfo) => {
    await otkryt(page, 1600);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Вход в «Админ»");
    await expect(page.getByText("RemLab Админ", { exact: true })).toBeVisible();
    await expect(page.getByLabel("Телефон")).toBeVisible();
    await expect(page.getByRole("button", { name: "Получить код в Телеграме" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Войти постоянным кодом" })).toBeVisible();
    const partnery = page.getByTestId("vhod-other");
    await expect(partnery).toHaveText("Вход для партнёров");
    await expect(partnery).toHaveAttribute("href", "/lk/vhod");
    await expect(page.getByText("Нет доступа?")).toBeVisible();
    // пустой телефон: запрос не уходит, показана ошибка поля (а не переход дальше)
    await page.getByRole("button", { name: "Получить код в Телеграме" }).click();
    await expect(page.getByText("Введите номер телефона.")).toBeVisible();
    await expect(page.locator('p[role="alert"]')).toHaveCount(1); // в адресной строке роль alert есть и у служебного блока Next — считаем только строку ошибки
    await expect(page).toHaveURL(new RegExp(`${ADMIN_VHOD}$`));
    await kadr(page, testInfo, "forma-pustoj-telefon");
  });

  test("действия: «Войти постоянным кодом» открывает вход кодом, «Вход для партнёров» ведёт на /lk/vhod", async ({ page }) => {
    await otkryt(page, 1600);
    await page.getByRole("button", { name: "Войти постоянным кодом" }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Вход постоянным кодом");
    await otkryt(page, 1600);
    await page.getByTestId("vhod-other").click();
    await expect(page).toHaveURL(/\/lk\/vhod$/);
  });

  test("права: без сессии форма видна, а разделы «Админа» закрыты", async ({ browser, baseURL }) => {
    const bez = await browser.newContext({ baseURL, storageState: { cookies: [], origins: [] } });
    const p = await bez.newPage();
    const vhod = await p.goto(ADMIN_VHOD, { waitUntil: "networkidle" });
    expect(vhod?.status()).toBe(200);
    for (const put of ["/admin/partners", "/admin/scheta", "/admin/journal"]) {
      const r = await p.goto(put, { waitUntil: "networkidle" });
      expect(r?.status(), `${put} без входа не открывается`).toBe(404);
      await expect(p.getByText("Получить код в Телеграме")).toHaveCount(0);
    }
    await bez.close();
  });

  for (const w of SHIRINY) {
    test(`ширина ${w}: нет горизонтальной прокрутки, поле и кнопка целиком на экране, цели не меньше 44 px`, async ({ page }, testInfo) => {
      await otkryt(page, w);
      const izm = await page.evaluate(() => ({
        scroll: document.documentElement.scrollWidth,
        client: document.documentElement.clientWidth,
      }));
      expect(izm.scroll, `scrollWidth ${izm.scroll} больше clientWidth ${izm.client}`).toBeLessThanOrEqual(izm.client);
      for (const el of [page.getByLabel("Телефон"), page.getByRole("button", { name: "Получить код в Телеграме" })]) {
        const b = await el.boundingBox();
        expect(b, "элемент на экране").not.toBeNull();
        expect(b!.x).toBeGreaterThanOrEqual(0);
        expect(b!.x + b!.width).toBeLessThanOrEqual(w);
      }
      for (const el of [page.getByRole("button", { name: "Получить код в Телеграме" }), page.getByRole("button", { name: "Войти постоянным кодом" }), page.getByTestId("vhod-other")]) {
        const b = await el.boundingBox();
        expect(b!.height, "высота кнопки").toBeGreaterThanOrEqual(44);
      }
      await kadr(page, testInfo, `forma-${w}`);
    });
  }

  test("доступность: у поля и кнопок есть имена, фокус стоит в поле телефона и идёт по порядку", async ({ page }) => {
    await otkryt(page, 1600);
    const phone = page.getByLabel("Телефон");
    await expect(phone).toBeFocused();
    await expect(phone).toHaveAttribute("type", "tel");
    const bezImeni = await page.evaluate(() =>
      [...document.querySelectorAll("button, a[href]")]
        .filter((e) => !((e.getAttribute("aria-label") ?? "") + (e as HTMLElement).innerText).trim())
        .map((e) => e.outerHTML.slice(0, 80)),
    );
    expect(bezImeni, "кнопки и ссылки без имени").toEqual([]);
    const poryadok: string[] = [];
    for (let i = 0; i < 3; i++) {
      await page.keyboard.press("Tab");
      poryadok.push(await page.evaluate(() => (document.activeElement as HTMLElement | null)?.innerText?.trim() ?? ""));
    }
    expect(poryadok).toEqual(["Получить код в Телеграме", "Войти постоянным кодом", "Вход для партнёров"]);
    // фокус виден: у сфокусированного элемента есть обводка
    const obvodka = await page.evaluate(() => {
      const s = getComputedStyle(document.activeElement as Element);
      return `${s.outlineStyle}|${s.outlineWidth}|${s.boxShadow}`;
    });
    expect(obvodka, "у фокуса есть обводка или тень").not.toBe("none|0px|none");
  });

  // Подсказка из макета: кнопка «?» («Подсказка») у поля и всплывающий текст. В работающем экране её нет: подсказка — постоянный
  // текст под заголовком. Показывать несуществующее нельзя, код экрана не меняется, поэтому — fixme с причиной (перечислено в сдаче).
  test.fixme("подсказка: кнопка «Подсказка» раскрывает текст про телефон администратора", async ({ page }) => {
    // причина: в components/lk/LoginForm.tsx нет кнопки «?» и всплывающего блока; текст макета «${PODSKAZKA_MAKETA}» на экране не выводится.
    await otkryt(page, 1600);
    await page.getByRole("button", { name: "Подсказка" }).click();
    await expect(page.getByText(PODSKAZKA_MAKETA)).toBeVisible();
  });

  test.fixme("права: администратор с живой сессией с /admin/vhod уходит в «Партнёры»", async ({ context, page }) => {
    // причина: нужна настоящая сессия администратора (секрет и запись кода в базе); подделывать её в тестовой базе нельзя, ключи владельца не берём.
    void context;
    await page.goto(ADMIN_VHOD);
    await expect(page).toHaveURL(/\/admin\/partners$/);
  });

  test.fixme("действия: верный телефон отправляет код в Телеграм и переводит на шаг кода", async ({ page }) => {
    // причина: шаг кода открывается только после ответа бота на настоящий номер; без подключённого бота и записанного в базе телефона администратора состояние не получить, выдуманных данных не заводим.
    await otkryt(page, 1600);
  });
});
