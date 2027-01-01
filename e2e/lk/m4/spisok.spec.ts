import { mkdirSync } from "node:fs";
import { join, resolve } from "node:path";
import { expect, test as base, type Page } from "@playwright/test";
import { ADMIN_COOKIE, signAdminToken } from "../../../lib/admin/session";
import type { MagaziniOtvet } from "../../../contracts/magaziny";
import { skipWithoutDb, startOwnServer, type OwnServer } from "../support/own-server";

// План Астры, задача 153 (Z3090): независимая проверка экрана M4 «Каталог → Магазины», состояние «spisok» (список магазинов).
// Z4216 (план Астры №152, решение Астры 01.01): экран доведён до макета «воздух» — подпись под заголовком, строка про фиды без магазина, таблица от 1280 px
// и карточки до 1279 px с семью показателями; проверка Z3090 перенесена сюда и дополнена этим (ширины 375 · 768 · 1440 · 1920). Данные — снимок каталога, на который указывает CATALOG_SNAPSHOT_DIR (при запуске — `tests/fixtures/magaziny`, лежит в репозитории,
// своих данных тест не выдумывает: строки сверяются с тем, что отдала ручка `/api/admin/magaziny`). Тексты заголовка, плиток и колонок — из макета
// (`maket-vse/sverka-en-dannye/izvlecheno.json`, ключ m4, состояние spisok).
// Z4393: сервер у файла СВОЙ (общий помощник `../support/own-server.ts`, Z4330): на СВОЕЙ пустой базе со схемой `db/init`, с выдуманными ключом и входом, снимком каталога
// `tests/fixtures/magaziny` и самоуборкой (сервер гасится, база удаляется). Нужна только `TEST_DATABASE_URL` (сервер Postgres, где можно создавать базы):
// без неё файл пропускается целиком, с ней — РАБОТАЕТ, а не пропускается. Кадры — в E2E_KADRY (по умолчанию test-results/m4-spisok-kadry).

const KADRY = process.env.E2E_KADRY ?? join("test-results", "m4-spisok-kadry");
const WIDTHS = [375, 768, 1440, 1920] as const;
/** Порог таблицы — как в макете M4: таблица от 1280 px, карточки до 1279 px (Tailwind xl). */
const TABLE_FROM = 1280;
const HEIGHT = 900;
const PATH = "/admin/magaziny";

skipWithoutDb();

// свой сервер файла: ключ подписи входа — выдуманный (сервер и проверка подписывают одним и тем же), снимок каталога лежит в репозитории
const KEY = "m4-spisok-test-only-own-key-0123456789abcdef";
const ENV = { TRIAL_OWN_KEY: KEY, NODE_ENV: "test" } as NodeJS.ProcessEnv;   // для подписи входа в проверке (тип ProcessEnv требует NODE_ENV)
let server: OwnServer | undefined;
// страницы и запросы идут на свой сервер файла; поднимается при первом тесте работника (beforeAll для этого рано: адрес нужен уже при создании страницы), гасится в afterAll
const test = base.extend({
  baseURL: async ({}, provide) => {
    server ??= await startOwnServer({ tag: "m4spisok", env: { TRIAL_OWN_KEY: KEY, CATALOG_SNAPSHOT_DIR: resolve("tests/fixtures/magaziny") } });
    await provide(server.baseURL);
  },
});
test.afterAll(async () => { await server?.stop(); });
// боевая сборка на общей cpu1 отвечает по 10–30 с на страницу: запас, чтобы проверки не падали по времени
test.describe.configure({ timeout: 90_000 });

async function otkryt(page: Page, baseURL: string | undefined, width: number) {
  await page.setViewportSize({ width, height: HEIGHT });
  await page.context().addCookies([{ name: ADMIN_COOKIE, value: signAdminToken(Date.now(), ENV)!, url: baseURL! }]);
  await page.goto(PATH);
  await expect(page.getByRole("heading", { level: 1, name: "Магазины" })).toBeVisible();
}

const spisokIzApi = async (page: Page): Promise<MagaziniOtvet> => {
  const r = await page.request.get("/api/admin/magaziny");
  expect(r.status(), "ручка списка магазинов у вошедшего владельца").toBe(200);
  return (await r.json()) as MagaziniOtvet;
};

/** Видимая строка/карточка магазина: на ПК (от 1280 px) — таблица, уже — карточки. */
const stroki = (page: Page, width: number) => (width >= TABLE_FROM ? page.locator("table[aria-label='Магазины'] tbody tr") : page.locator("[data-testid='shops-cards'] a[data-row-link]"));
const num = (n: number): string => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
/** Склонение по числу (1 / 2–4 / 5–20) — как lib/format/plural на странице. */
const ru = (n: number, one: string, few: string, many: string): string => (n % 10 === 1 && n % 100 !== 11 ? one : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? few : many);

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

      // подпись под заголовком и строка про фиды без магазина (макет M4 «воздух»); строка — по ответу ручки
      await expect(page.getByText("Фиды, товары и готовность 3D", { exact: true }), "подпись под «Магазины»").toBeVisible();
      // null — ручка не знает файлов фидов: строки нет совсем («не знаю» ≠ «потерянных нет»)
      const fidy = api.fidy_bez_magazina;
      if (fidy === null) await expect(page.getByTestId("fidy-bez-magazina")).toHaveCount(0);
      else {
        const fidyText = fidy.length === 0 ? "Фидов без магазина нет"
          : `${fidy.length > 1 ? "Фиды" : "Фид"} без магазина: ${fidy.map((f) => (f.offerov === 0 ? "пусто" : `${num(f.offerov)} ${ru(f.offerov, "предложение", "предложения", "предложений")}`)).join(" · ")}`;
        await expect(page.getByTestId("fidy-bez-magazina")).toHaveText(fidyText);
      }

      // колонки таблицы — только на ПК от 1280 px, уже — карточки с теми же показателями
      if (w >= TABLE_FROM) {
        const table = page.getByRole("grid", { name: "Магазины" }).or(page.getByRole("table", { name: "Магазины" }));
        await expect(table.first()).toBeVisible();
        for (const c of ["Магазин", "Товаров", "Активных", "В наличии", "Модель есть", "Запуск", "Статус"]) await expect(table.first().getByText(c, { exact: true }).first(), `колонка «${c}»`).toBeVisible();
        await expect(page.getByTestId("shops-cards")).toBeHidden();
      } else {
        // у React Aria у таблицы роль grid, а getByRole не видит скрытое — поэтому смотрим по тегу: таблица есть в странице (одна), но не показана
        const tag = page.locator("table[aria-label='Магазины']");
        await expect(tag, "таблица магазинов есть в странице, но скрыта до 1280 px").toHaveCount(1);
        await expect(tag).toBeHidden();
        await expect(page.getByRole("grid", { name: "Магазины" }).or(page.getByRole("table", { name: "Магазины" })), "ни grid, ни table не видны до 1280 px").toHaveCount(0);
        const cards = page.getByTestId("shops-cards").locator("section");
        for (const m of api.magaziny) {
          const nal = m.v_nalichii === null ? "нет данных" : num(m.v_nalichii);
          const card = cards.filter({ has: page.getByText(m.domain, { exact: true }) });
          await expect(card, `одна карточка ${m.domain}`).toHaveCount(1);
          await expect(card, `карточка ${m.domain}: товаров, активных, в наличии`).toContainText(`${num(m.tovarov)} ${ru(m.tovarov, "товар", "товара", "товаров")} · активных ${num(m.aktivnyh)} · в наличии ${nal}`);
          await expect(card, `карточка ${m.domain}: модель есть, запуск`).toContainText(`модель есть ${num(m.model_est)} (из них принято`);
          await expect(card, `карточка ${m.domain}: «· запуск» и дата/«нет успеха» одной строкой`).toContainText(m.obnovlen ? /· запуск\s*\S/ : /· запуск\s*нет успеха/);
        }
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
      await expect(page).toHaveURL(new RegExp(`${PATH}/${m.id}$`));   // дождаться перехода: иначе «Назад» уходит раньше него (375 px, Z4216 — гонка)
      await page.goBack();
      await expect(page.getByRole("heading", { level: 1, name: "Магазины" })).toBeVisible();
    });

    test(`клавиатура и подписи: Tab доходит до строки магазина, фокус виден, у кнопок и ссылок есть имя`, async ({ page }) => {
      // идём Tab по странице, пока фокус не окажется на строке/карточке/ссылке магазина (не больше 80 нажатий — меню длинное).
      // На ПК таблица React Aria — одна остановка Tab: фокус встаёт на строку (в ней ссылка на магазин), на телефоне — на ссылку во всю карточку.
      // Список приходит ручкой после заголовка: без ожидания Tab пробегает страницу раньше строк (Z4216 — гонка под нагрузкой cpu1, 3 ширины из 4).
      await expect(stroki(page, w).first()).toBeVisible();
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
    const old = signAdminToken(Date.now() - 3 * 60 * 60 * 1000, ENV)!;   // вход живёт 2 часа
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
