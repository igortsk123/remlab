import { test, expect, type Page, type TestInfo } from "@playwright/test";

// План Астры №171 (тип В, M4 «Магазины», состояние katalog = «Все товары»: товары всех магазинов одним списком + дерево категорий).
// Независимая проверка: код экрана не трогаем. Состояния и подписи — из макета (maket-vse/sverka-en-dannye/izvlecheno.json, ключ m4, katalog).
//
// ЧТО ЕСТЬ НА ДЕЛЕ (замерено на 0d09c3901): в `app/admin/(kabinet)/magaziny` — только список магазинов, магазин `[shop]`, товар `[id]`, фид `[feed]`;
// ручки `/api/admin/magaziny/**` — только по одному магазину (`[mid]/tovary`); в `contracts/magaziny.ts` нет категорий и «всех магазинов».
// Экрана «Все товары» ещё нет (его делает задача типа Б №170, данные — №169), поэтому:
//   • РАБОТАЕТ СЕЙЧАС (без базы): права — без входа раздел и его ручки отвечают «404», как и у любой другой страницы «Админа»;
//     страница-404 на 4 ширинах не едет вбок и ничего не показывает из каталога. Это же — страховка, что новый экран не выйдет «открытым».
//   • test.fixme с ПРИЧИНОЙ — действия состояния, дерево категорий, доступность и кадры вошедшего владельца: на нём нет ни маршрута, ни данных,
//     а выдуманные данные запрещены. Тела написаны по макету — когда экран появится, достаточно заменить `test.fixme` на `test` и указать KATALOG_URL.

const SHIRINY = [375, 768, 1600, 1920] as const;
/** Путь экрана «Все товары» — станет известен после задачи №170; до этого пусто, и проверки вошедшего владельца остаются в fixme. */
const KATALOG_URL = process.env.E2E_KATALOG_URL ?? "";

const PRICHINA = "экрана «Все товары» по всем магазинам ещё нет: в app/admin/(kabinet)/magaziny нет такого маршрута, в contracts/magaziny.ts нет категорий (задачи №169/№170 не приняты)";

/** Кадр в папку отчёта этого прогона (`test-results/…`), имя — по ширине. */
async function kadr(page: Page, testInfo: TestInfo, imya: string) {
  await page.screenshot({ path: testInfo.outputPath(`${imya}.png`), fullPage: false });
}

const vbok = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);

// ───────────────────────── права: без входа ничего не видно ─────────────────────────

test.describe("M4 katalog · права (без входа)", () => {
  const STRANICY = ["/admin/magaziny", "/admin/magaziny/900001"];
  const RUCHKI = ["/api/admin/magaziny", "/api/admin/magaziny/900001/tovary", "/api/admin/magaziny/900001/tovary.csv", "/api/admin/magaziny/900001/fidy"];

  for (const put of STRANICY) {
    test(`${put}: без входа — 404 и ни одного слова из каталога`, async ({ page }) => {
      const r = await page.goto(put, { waitUntil: "load" });
      expect(r?.status(), `код ответа ${put}`).toBe(404);
      const tekst = await page.locator("body").innerText();
      for (const slovo of ["Все товары", "Товары всех магазинов", "Категории", "Сбросить всё", "hoff.ru", "divan.ru", "Модель есть"]) {
        expect(tekst, `«${slovo}» виден без входа`).not.toContain(slovo);
      }
    });
  }

  for (const put of RUCHKI) {
    test(`${put}: без входа — 404 без данных`, async ({ request }) => {
      const r = await request.get(put);
      expect(r.status(), `код ответа ${put}`).toBe(404);
      const tekst = await r.text();
      expect(tekst, "в ответе нет данных магазинов").not.toMatch(/"tovarov"|"magaziny"|"items"/);
    });
  }

  test("поддельная cookie входа (чужая подпись) — тоже 404, в страницу и в ручку", async ({ browser, baseURL }) => {
    const chuzhaya = `${Date.now() + 3_600_000}.${"0".repeat(64)}`;
    const ctx = await browser.newContext({ baseURL, storageState: { cookies: [{ name: "lk_admin", value: chuzhaya, domain: new URL(baseURL!).hostname, path: "/", httpOnly: true, secure: false, sameSite: "Lax", expires: -1 }], origins: [] } });
    const page = await ctx.newPage();
    const r1 = await page.goto("/admin/magaziny", { waitUntil: "load" });
    expect(r1?.status(), "страница с чужой cookie").toBe(404);
    const r2 = await ctx.request.get("/api/admin/magaziny");
    expect(r2.status(), "ручка с чужой cookie").toBe(404);
    await ctx.close();
  });

  test("слова и ссылки раздела не торчат в публичных страницах", async ({ page }) => {
    for (const put of ["/try", "/privacy"]) {
      await page.goto(put, { waitUntil: "load" });
      const html = await page.content();
      expect(html, `ссылка на «Админ» в ${put}`).not.toContain("/admin/magaziny");
    }
  });

  for (const w of SHIRINY) {
    test(`${w} px: страница «нет такой страницы» не едет вбок, есть что нажать`, async ({ page }, testInfo) => {
      await page.setViewportSize({ width: w, height: w < 600 ? 800 : 900 });
      const r = await page.goto("/admin/magaziny", { waitUntil: "load" });
      expect(r?.status()).toBe(404);
      expect(await vbok(page), "страница шире экрана").toBeLessThanOrEqual(1);
      await kadr(page, testInfo, `katalog-bez-vhoda-${w}`);
    });
  }
});

// ───────────────────── состояние katalog у вошедшего владельца — ждёт экран ─────────────────────

test.describe("M4 katalog · вошедший владелец", () => {
  test.fixme(true, PRICHINA);

  test("«Все товары»: заголовок, плитки, дерево категорий, фильтры, таблица — как в макете", async ({ page }) => {
    await page.goto(KATALOG_URL);
    await expect(page.getByRole("heading", { level: 1, name: "Все товары" })).toBeVisible();
    await expect(page.getByText("Товары всех магазинов в одном списке")).toBeVisible();
    for (const p of ["Товаров", "Модель есть", "Требуют внимания", "Категории"]) await expect(page.getByText(p, { exact: false }).first()).toBeVisible();
    await expect(page.getByPlaceholder(/Название или артикул/)).toBeVisible();
    for (const f of ["Магазин", "Наличие", "Проверка"]) await expect(page.getByLabel(new RegExp(f))).toBeVisible();
    await expect(page.getByRole("columnheader", { name: "Товар" })).toBeVisible();
  });

  test("действие «категория»: выбор «Диваны › Угловые» ставит метку и сужает список, «Сбросить всё» возвращает", async ({ page }) => {
    await page.goto(KATALOG_URL);
    const bylo = await page.getByRole("row").count();
    await page.getByText("Угловые", { exact: true }).click();
    await expect(page.getByText(/Категория: Диваны › Угловые/)).toBeVisible();
    expect(await page.getByRole("row").count()).toBeLessThan(bylo);
    await page.getByRole("button", { name: "Сбросить всё" }).click();
    await expect(page.getByText(/Категория: Диваны › Угловые/)).toHaveCount(0);
    expect(await page.getByRole("row").count()).toBe(bylo);
  });

  test("действие «поиск» и фильтры не ломают страницу, пустой результат — понятное «ничего нет», а не белый экран", async ({ page }) => {
    await page.goto(KATALOG_URL);
    await page.getByPlaceholder(/Название или артикул/).fill("такого-товара-нет-zzz");
    await expect(page.getByText(/ничего не найдено|нет товаров|пока пусто/i)).toBeVisible();
  });

  test("страницы списка: «Вперёд» и «Назад», подпись «1–20 из N»", async ({ page }) => {
    await page.goto(KATALOG_URL);
    await expect(page.getByText(/1–20 из [\d\s]+/)).toBeVisible();
    await page.getByRole("button", { name: "Вперёд" }).click();
    await expect(page.getByText(/21–40 из/)).toBeVisible();
    await page.getByRole("button", { name: "Назад" }).click();
    await expect(page.getByText(/1–20 из/)).toBeVisible();
  });

  for (const w of SHIRINY) {
    test(`${w} px: без прокрутки вбок, цели ≥ 44 px на телефоне, кадр`, async ({ page }, testInfo) => {
      await page.setViewportSize({ width: w, height: w < 600 ? 800 : 900 });
      await page.goto(KATALOG_URL);
      await expect(page.getByRole("heading", { level: 1, name: "Все товары" })).toBeVisible();
      expect(await vbok(page), "страница шире экрана").toBeLessThanOrEqual(1);
      if (w <= 375) {
        const malenkie = await page.evaluate(() => [...document.querySelectorAll("button, a[href], input, select")].filter((e) => { const r = e.getBoundingClientRect(); return r.width > 0 && (r.height < 44) && getComputedStyle(e).visibility !== "hidden"; }).map((e) => (e.textContent || e.getAttribute("aria-label") || e.tagName).trim().slice(0, 30)));
        expect(malenkie, "цели меньше 44 px").toEqual([]);
      }
      await kadr(page, testInfo, `katalog-${w}`);
    });
  }

  test("доступность: у каждой кнопки и поля есть имя, фокус виден, порядок Tab идёт по экрану", async ({ page }) => {
    await page.goto(KATALOG_URL);
    const bezImeni = await page.evaluate(() => [...document.querySelectorAll("button, input, select, a[href]")].filter((e) => !((e.getAttribute("aria-label") || e.textContent || (e as HTMLInputElement).placeholder || "").trim() || document.querySelector(`label[for="${e.id}"]`))).map((e) => e.outerHTML.slice(0, 80)));
    expect(bezImeni, "элементы без имени").toEqual([]);
    await page.keyboard.press("Tab");
    const kontur = await page.evaluate(() => { const a = document.activeElement as HTMLElement | null; if (!a) return ""; const s = getComputedStyle(a); return `${s.outlineStyle}|${s.outlineWidth}|${s.boxShadow}`; });
    expect(kontur, "у фокуса нет видимой рамки").not.toMatch(/^none\|0px\|none$/);
  });
});
// Не сделано и не обещано: «вошедший партнёр не видит раздел» — нужен второй вход на базе; отдельная проверка после появления экрана.
