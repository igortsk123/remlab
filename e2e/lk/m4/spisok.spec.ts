import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { ADMIN_COOKIE, signAdminToken } from "../../../lib/admin/session";
import type { MagaziniOtvet } from "../../../contracts/magaziny";

// План Астры, задача 153 (Z3090): независимая проверка уже работающего экрана M4 «Каталог → Магазины», состояние «spisok» (список магазинов).
// Код экрана не менялся. Данные — снимок каталога, на который указывает CATALOG_SNAPSHOT_DIR (при запуске — `tests/fixtures/magaziny`, лежит в репозитории,
// своих данных тест не выдумывает: строки сверяются с тем, что отдала ручка `/api/admin/magaziny`). Тексты заголовка, плиток и колонок — из макета
// (`maket-vse/sverka-en-dannye/izvlecheno.json`, ключ m4, состояние spisok).
// Нужны переменные сервера и теста (одни и те же): TRIAL_OWN_KEY (≥ 32 знаков), DATABASE_URL (пустая тестовая база с таблицей admin_revoked_sessions),
// CATALOG_SNAPSHOT_DIR. Кадры — в E2E_KADRY (по умолчанию test-results/m4-spisok-kadry).

const KADRY = process.env.E2E_KADRY ?? join("test-results", "m4-spisok-kadry");
const WIDTHS = [375, 768, 1600, 1920] as const;
const HEIGHT = 900;
const PATH = "/admin/magaziny";

// боевая сборка на общей cpu1 отвечает по 10–30 с на страницу: запас, чтобы проверки не падали по времени
test.describe.configure({ timeout: 90_000 });
// без ключа владельца `signAdminToken` даёт null, и addCookies падает «expected string, got object» (CI: общий сервер e2e без TRIAL_OWN_KEY;
// спека попала в CI с Z3826 — деление частей видит подпапки). Как у соседней `kategorii.spec.ts`: пропуск ≠ зелёный, запуск — по шапке файла.
test.skip(!process.env.TRIAL_OWN_KEY, "нет TRIAL_OWN_KEY: сервер не знает подписи входа — см. шапку файла; пропуск ≠ зелёный");

async function otkryt(page: Page, baseURL: string | undefined, width: number) {
  await page.setViewportSize({ width, height: HEIGHT });
  await page.context().addCookies([{ name: ADMIN_COOKIE, value: signAdminToken(Date.now())!, url: baseURL! }]);
  await page.goto(PATH);
  await expect(page.getByRole("heading", { level: 1, name: "Магазины" })).toBeVisible();
}

const spisokIzApi = async (page: Page): Promise<MagaziniOtvet> => {
  const r = await page.request.get("/api/admin/magaziny");
  expect(r.status(), "ручка списка магазинов у вошедшего владельца").toBe(200);
  return (await r.json()) as MagaziniOtvet;
};

/** Видимая строка/карточка магазина: на ПК — таблица (md и шире), на телефоне — карточки. */
const stroki = (page: Page, width: number) => (width >= 768 ? page.locator("table[aria-label='Магазины'] tbody tr") : page.locator("div.md\\:hidden a[data-row-link]"));

for (const w of WIDTHS) {
  test.describe(`M4 · список · ${w} px`, () => {
    test.beforeEach(async ({ page, baseURL }) => {
      await otkryt(page, baseURL, w);
    });

    test(`заголовок, плитки, колонки и строки как в макете и в ответе ручки; без горизонтальной прокрутки; кадр`, async ({ page }, testInfo) => {
      const api = await spisokIzApi(page);
      expect(api.magaziny.length, "в снимке есть магазины (иначе состояние «spisok» не получить без выдуманных данных)").toBeGreaterThan(0);

      // плитки шапки — три числа, подписи из макета
      for (const t of ["Товаров", "Модель есть", "Требуют внимания"]) await expect(page.getByText(t, { exact: true }).first(), `плитка «${t}»`).toBeVisible();

      // колонки таблицы — только на ПК и планшете (≥ 768), на телефоне вместо них карточки
      if (w >= 768) {
        const table = page.getByRole("grid", { name: "Магазины" }).or(page.getByRole("table", { name: "Магазины" }));
        await expect(table.first()).toBeVisible();
        for (const c of ["Магазин", "Товаров", "Активных", "В наличии", "Модель есть", "Запуск", "Статус"]) await expect(table.first().getByText(c, { exact: true }).first(), `колонка «${c}»`).toBeVisible();
      } else {
        await expect(page.getByRole("table", { name: "Магазины" })).toBeHidden();
      }

      // строк столько же, сколько магазинов в ответе ручки; у каждого виден домен
      await expect(stroki(page, w)).toHaveCount(api.magaziny.length);
      for (const m of api.magaziny) await expect(page.getByText(m.domain, { exact: true }).locator("visible=true").first(), `магазин ${m.domain}`).toBeVisible();

      // страница вбок не едет
      const wide = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
      expect(wide.sw, `ширина ${w}: страница шире окна (${wide.sw} > ${wide.cw})`).toBeLessThanOrEqual(wide.cw + 1);

      mkdirSync(KADRY, { recursive: true });
      const png = join(KADRY, `spisok-${w}.png`);
      await page.screenshot({ path: png, fullPage: true });
      await testInfo.attach(`spisok-${w}`, { path: png, contentType: "image/png" });
    });

    test(`переход в магазин и возврат: список → карточка → «Магазины» → тот же список`, async ({ page }) => {
      const api = await spisokIzApi(page);
      const m = api.magaziny[0]!;
      await page.getByRole("link", { name: new RegExp(m.domain.replace(/\./g, "\\.")) }).first().click();
      await expect(page).toHaveURL(new RegExp(`${PATH}/${m.id}$`));
      await expect(page.getByRole("heading", { level: 1, name: m.domain })).toBeVisible();
      await page.getByRole("link", { name: "Магазины", exact: true }).first().click();
      await expect(page).toHaveURL(new RegExp(`${PATH}$`));
      await expect(stroki(page, w)).toHaveCount(api.magaziny.length);
      // и кнопка «Назад» браузера после перехода вперёд приводит к тому же списку
      await page.getByRole("link", { name: new RegExp(m.domain.replace(/\./g, "\\.")) }).first().click();
      await page.goBack();
      await expect(page.getByRole("heading", { level: 1, name: "Магазины" })).toBeVisible();
    });

    test(`клавиатура и подписи: Tab доходит до строки магазина, фокус виден, у кнопок и ссылок есть имя`, async ({ page }) => {
      // идём Tab по странице, пока фокус не окажется на строке/карточке/ссылке магазина (не больше 80 нажатий — меню длинное).
      // На ПК таблица React Aria — одна остановка Tab: фокус встаёт на строку (в ней ссылка на магазин), на телефоне — на ссылку во всю карточку.
      let got: { href: string; ring: boolean } | null = null;
      for (let i = 0; i < 80 && !got; i++) {
        await page.keyboard.press("Tab");
        got = await page.evaluate(() => {
          const el = document.activeElement as HTMLElement | null;
          if (!el) return null;
          const link = el.matches("a") ? el : el.querySelector<HTMLElement>('a[href*="/admin/magaziny/"]');
          const href = link?.getAttribute("href") ?? "";
          if (!/\/admin\/magaziny\/\d+$/.test(href)) return null;
          // кольцо может быть на самом элементе или на строке/карточке, в которой он лежит
          const visible = (e: Element) => { const cs = getComputedStyle(e); return (cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) > 0) || (cs.boxShadow !== "none" && cs.boxShadow !== ""); };
          const host = el.closest("section, tr, [role=row]");
          const ring = visible(el) || (host !== null && visible(host));
          return { href, ring };
        });
      }
      expect(got, "Tab не дошёл до строки или ссылки магазина за 80 нажатий").not.toBeNull();
      expect(got!.ring, "на строке магазина с клавиатуры нет видимого фокуса").toBe(true);
      // Enter открывает магазин (то же, что нажатие мышью)
      await page.keyboard.press("Enter");
      await expect(page).toHaveURL(/\/admin\/magaziny\/\d+$/);

      // имя у каждой кнопки и ссылки в видимой части страницы
      const bezImeni = await page.evaluate(() =>
        [...document.querySelectorAll<HTMLElement>("main a, main button, nav a, nav button, header button, header a, [role=button]")]
          .filter((e) => e.offsetParent !== null)
          .filter((e) => !(e.getAttribute("aria-label") ?? e.textContent ?? "").trim() && !e.getAttribute("aria-labelledby") && !e.getAttribute("title"))
          .map((e) => `${e.tagName.toLowerCase()}[${e.getAttribute("href") ?? e.className.toString().slice(0, 40)}]`),
      );
      expect(bezImeni, "кнопки и ссылки без подписи").toEqual([]);
    });
  });
}

test.describe("M4 · список · права: кто видит, кто нет", () => {
  test("без входа страница и ручка — 404, ничего про магазины не показано", async ({ page, request }) => {
    const r = await page.goto(PATH);
    expect(r?.status(), "страница без входа").toBe(404);
    await expect(page.getByRole("heading", { level: 1, name: "Магазины" })).toHaveCount(0);
    expect((await request.get("/api/admin/magaziny")).status(), "ручка без входа").toBe(404);
  });

  test("поддельная cookie входа — тоже 404 (страница и ручка)", async ({ page, baseURL }) => {
    await page.context().addCookies([{ name: ADMIN_COOKIE, value: `${Date.now() + 3_600_000}.${"0".repeat(64)}`, url: baseURL! }]);
    expect((await page.goto(PATH))?.status()).toBe(404);
    expect((await page.request.get("/api/admin/magaziny")).status()).toBe(404);
  });

  test("просроченная cookie входа — 404", async ({ page, baseURL }) => {
    const old = signAdminToken(Date.now() - 3 * 60 * 60 * 1000)!;   // вход живёт 2 часа
    await page.context().addCookies([{ name: ADMIN_COOKIE, value: old, url: baseURL! }]);
    expect((await page.goto(PATH))?.status()).toBe(404);
  });

  test("владелец вошёл — страница 200 и список; «Выйти» закрывает доступ", async ({ page, baseURL }) => {
    await otkryt(page, baseURL, 1600);
    await page.getByRole("button", { name: "Выйти" }).or(page.getByRole("link", { name: "Выйти" })).first().click();
    await page.waitForLoadState("networkidle");
    expect((await page.goto(PATH))?.status(), "после «Выйти» страница снова закрыта").toBe(404);
  });
});
