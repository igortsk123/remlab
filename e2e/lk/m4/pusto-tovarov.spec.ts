// Z3106 (план Астры №177, тип В, M4 «Магазины», состояние pusto-tovarov): независимая e2e-проверка уже работающего экрана. Код экрана не менялся.
// Состояние «пусто в списке товаров»: у магазина есть товары, но по выбранным условиям (наличие / поиск) ничего нет → «Ничего не найдено» и кнопка «Сбросить фильтры».
// Данные — настоящие снимки каталога из tests/fixtures/magaziny (tvoydom.ru, mid 99272: один товар «Тумба прикроватная «Рива»», наличие «есть»); ничего не выдумано.
// Что проверяем: действия состояния (фильтр, поиск, сброс), права (без входа закрыто, сотрудник и владелец), ширины 375/768/1600/1920 без горизонтальной прокрутки,
// доступность (названия у полей и кнопок, фокус с клавиатуры виден), кадр на каждую ширину — в папку отчёта (`test-results`), имя кадра несёт экран, состояние, роль, язык и ширину.
// Нужна тестовая база (TEST_DATABASE_URL: входу «Админ» нужна таблица отозванных входов) и сборка (`pnpm build`), как у остальных e2e на настоящем сервере.

import { spawn, type ChildProcess } from "node:child_process";
import { readFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import postgres from "postgres";
import { ADMIN_COOKIE, signAdminToken } from "../../../lib/admin/session";
import { normalizePhone } from "../../../lib/lk/phone";

const DB = process.env.TEST_DATABASE_URL;
const PORT = Number(process.env.LK_M4_E2E_PORT) || 3011;
const BASE = `http://127.0.0.1:${PORT}`;
const KEY = "e2e-lk-m4-own-key-0123456789abcdefghij"; // ≥ 32 знаков: без него вход «Админ» не подписывается
const OWNER_PHONE = "+7 900 111-22-67";
const STAFF_PHONE = "+7 900 111-33-21"; // маска другая: «+7 900 ***-**-21» ≠ «+7 900 ***-**-67», различить можно
const SHOP = 99272;
const SHOP_URL = `${BASE}/admin/magaziny/${SHOP}`;
const TOVAR = "Тумба прикроватная «Рива»";
const WIDTHS = [375, 768, 1600, 1920] as const;
const HEIGHT = (w: number): number => (w <= 375 ? 667 : w <= 768 ? 1024 : 900);

test.skip(!DB, "нужна тестовая база (TEST_DATABASE_URL)");

let server: ChildProcess;
let pg: ReturnType<typeof postgres>;

const cookieOf = (phone: string): string => signAdminToken(Date.now(), { TRIAL_OWN_KEY: KEY } as unknown as NodeJS.ProcessEnv, normalizePhone(phone)!)!;
async function enter(context: BrowserContext, phone: string): Promise<void> {
  await context.addCookies([{ name: ADMIN_COOKIE, value: cookieOf(phone), url: BASE }]);
}

test.beforeAll(async () => {
  test.setTimeout(180_000);
  pg = postgres(DB!, { max: 1, onnotice: () => undefined });
  await pg.unsafe(readFileSync(path.resolve("db/init/082-admin-revoked-sessions.sql"), "utf8")); // вход «Админ» сверяется со списком отозванных
  // сервер — напрямую через node (не через `node_modules/.bin/next`: это shell-обёртка, её гасили, а сам next-server оставался жить) и своей группой процессов, чтобы погасить целиком
  server = spawn(process.execPath, [path.join(process.cwd(), "node_modules/next/dist/bin/next"), "start", "-p", String(PORT)], {
    stdio: "ignore",
    detached: true,
    env: {
      ...process.env,
      DATABASE_URL: DB!,
      TRIAL_OWN_KEY: KEY,
      ADMIN_PHONES: `${OWNER_PHONE},${STAFF_PHONE}`,
      ADMIN_OWNER_PHONES: OWNER_PHONE,
      CATALOG_SNAPSHOT_DIR: path.resolve("tests/fixtures/magaziny"),
      REMLAB_FAKE_AI: "1",
    },
  });
  for (let i = 0; i < 120; i++) {
    if ((await fetch(`${BASE}/admin/vhod`).catch(() => null))?.ok) return;
    await new Promise((r) => setTimeout(r, 1000));
  }
  throw new Error("сервер не поднялся");
});

test.afterAll(async () => {
  if (server?.pid) {
    try {
      process.kill(-server.pid); // вся группа своего сервера
    } catch {
      server.kill();
    }
  }
  await pg?.end({ timeout: 2 });
});

// баннер cookie закрыт (он внизу экрана и перекрывал бы кнопки); вход — каждому тесту свой
test.use({ storageState: { cookies: [], origins: [{ origin: BASE, localStorage: [{ name: "remlab-cookies", value: "ok" }] }] } });

/** Товар в списке: на телефоне рисуются карточки, таблица скрыта (и наоборот) — берём тот экземпляр, что виден. */
const tovarVidno = (page: Page) => page.getByText(TOVAR).locator("visible=true").first();

/** Страница магазина с товарами: ждём, пока список загрузился. */
async function openShop(page: Page): Promise<void> {
  await page.goto(SHOP_URL);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("tvoydom.ru");
  await expect(tovarVidno(page)).toBeVisible();
}

/** Состояние pusto-tovarov: выбрали «Наличие: нет» — у единственного товара наличие «есть», список пуст. */
async function toEmpty(page: Page): Promise<void> {
  await page.getByRole("combobox", { name: "Наличие" }).selectOption({ label: "Наличие: нет" });
  await expect(page.getByText("Ничего не найдено")).toBeVisible();
}

test.describe("права: кто видит экран", () => {
  test("без входа страница и ручки закрыты (404), ни названия магазина, ни товара", async ({ page, request }) => {
    const r = await page.goto(SHOP_URL);
    expect(r?.status()).toBe(404);
    await expect(page.getByText(TOVAR)).toHaveCount(0);
    await expect(page.getByText("tvoydom.ru")).toHaveCount(0);
    for (const p of ["/api/admin/magaziny", `/api/admin/magaziny/${SHOP}/tovary`, `/api/admin/magaziny/${SHOP}/tovary.csv`]) expect((await request.get(`${BASE}${p}`)).status(), p).toBe(404);
  });

  test("поддельный вход (чужая подпись) — тоже закрыто", async ({ page, context }) => {
    await context.addCookies([{ name: ADMIN_COOKIE, value: `${Date.now() + 3_600_000}.${"0".repeat(64)}`, url: BASE }]);
    expect((await page.goto(SHOP_URL))?.status()).toBe(404);
  });

  test("владелец видит список и кнопку «Скачать список (CSV)»", async ({ page, context }) => {
    await enter(context, OWNER_PHONE);
    await openShop(page);
    await expect(page.getByTestId("csv")).toBeVisible();
    await expect(page.getByRole("link", { name: "Скачать список (CSV)" })).toBeVisible();
  });

  test("сотрудник «Админа» видит тот же список, но кнопки CSV у него нет", async ({ page, context }) => {
    await enter(context, STAFF_PHONE);
    await openShop(page);
    await expect(page.getByTestId("csv")).toHaveCount(0);
    await expect(page.getByText("Скачать список (CSV)")).toHaveCount(0);
  });
});

test.describe("действия состояния pusto-tovarov", () => {
  test.beforeEach(async ({ context }) => { await enter(context, OWNER_PHONE); });

  test("«Наличие: нет» → пустой список, подсказка и «Сбросить фильтры»; сброс возвращает товар", async ({ page }) => {
    await openShop(page);
    await toEmpty(page);
    await expect(page.getByText(TOVAR)).toHaveCount(0);
    await expect(page.getByTestId("tovarov-net-podskazka")).toHaveText("По этим условиям товаров нет. Сбросьте фильтры или поменяйте поиск.");
    await expect(page.getByTestId("csv")).toHaveCount(0); // нечего скачивать — кнопки нет даже у владельца
    await page.getByRole("button", { name: "Сбросить фильтры" }).click();
    await expect(tovarVidno(page)).toBeVisible();
    await expect(page.getByText("Ничего не найдено")).toHaveCount(0);
    await expect(page.getByRole("combobox", { name: "Наличие" })).toHaveValue("all");
    await expect(page.getByTestId("csv")).toBeVisible();
  });

  test("поиск без совпадений → то же пустое состояние; сброс очищает и поле поиска", async ({ page }) => {
    await openShop(page);
    const search = page.getByRole("textbox", { name: "Название или артикул" });
    await search.fill("такого-товара-нет-нигде");
    await expect(page.getByText("Ничего не найдено")).toBeVisible();
    await page.getByRole("button", { name: "Сбросить фильтры" }).click();
    await expect(search).toHaveValue("");
    await expect(tovarVidno(page)).toBeVisible();
  });

  test("пустой список ≠ «Товаров нет»: фильтр подписан словами про условия, а не про фид", async ({ page }) => {
    await openShop(page);
    await toEmpty(page);
    await expect(page.getByText("Товаров нет", { exact: true })).toHaveCount(0);
    await expect(page.getByText("Фид ничего не отдал")).toHaveCount(0);
  });

  test("вкладка «Фиды» остаётся рабочей в пустом состоянии, возврат на «Товары» не теряет выбранное", async ({ page }) => {
    await openShop(page);
    await toEmpty(page);
    await page.getByRole("tab", { name: /Фиды/ }).click();
    await expect(page).toHaveURL(/tab=fidy/);
    await expect(page.getByTestId("fid-pravilo")).toBeVisible();
    await page.getByRole("tab", { name: /Товары/ }).click();
    await expect(tovarVidno(page)).toBeVisible(); // вкладка собрана заново: условия сброшены, товары видны
  });
});

for (const w of WIDTHS) {
  test.describe(`ширина ${w}`, () => {
    test.use({ viewport: { width: w, height: HEIGHT(w) } });
    test.beforeEach(async ({ context }) => { await enter(context, OWNER_PHONE); });

    test(`${w}: без горизонтальной прокрутки и с кадром — и со списком, и в пустом состоянии`, async ({ page }, info) => {
      const noScroll = async (what: string): Promise<void> => {
        const o = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth, bw: document.body.scrollWidth }));
        expect(o.sw, `${what}: страница шире окна (${o.sw} > ${o.cw})`).toBeLessThanOrEqual(o.cw);
        expect(o.bw, `${what}: тело шире окна (${o.bw} > ${o.cw})`).toBeLessThanOrEqual(o.cw);
      };
      await openShop(page);
      await noScroll("список");
      await toEmpty(page);
      await noScroll("пусто");
      const box = await page.getByRole("button", { name: "Сбросить фильтры" }).boundingBox(); // кнопка сброса целиком внутри ширины окна, не уехала за край
      expect(box, "кнопка сброса не нарисована").not.toBeNull();
      expect(box!.x, "кнопка сброса левее края").toBeGreaterThanOrEqual(0);
      expect(box!.x + box!.width, "кнопка сброса правее края").toBeLessThanOrEqual(w);
      // кадр в папку отчёта: экран__состояние__роль__язык__ширина (язык — русский, английского экрана нет)
      const file = info.outputPath(`m4__pusto-tovarov__owner__ru__w${w}.png`);
      await page.screenshot({ path: file, fullPage: true });
      await info.attach(`m4__pusto-tovarov__owner__ru__w${w}`, { path: file, contentType: "image/png" });
    });

    test(`${w}: у поля поиска, фильтров и кнопки есть названия, фокус с клавиатуры виден`, async ({ page }) => {
      await openShop(page);
      await toEmpty(page);
      // у каждого поля и кнопки на экране есть название для экранного диктора
      const unnamed = await page.evaluate(() => {
        const bad: string[] = [];
        for (const el of Array.from(document.querySelectorAll<HTMLElement>("main button, main input, main select, main [role=tab]"))) {
          const r = el.getBoundingClientRect();
          if (r.width === 0 || r.height === 0) continue; // скрыто на этой ширине
          const name = (el.getAttribute("aria-label") ?? "").trim() || (el.textContent ?? "").trim() || (el.id && document.querySelector(`label[for="${el.id}"]`)?.textContent?.trim()) || (el.getAttribute("aria-labelledby") ?? "");
          if (!name) bad.push(`${el.tagName.toLowerCase()}${el.className ? "." + String(el.className).split(" ")[0] : ""}`);
        }
        return bad;
      });
      expect(unnamed, "без названия").toEqual([]);
      // Tab проходит по полям и доходит до «Сбросить фильтры»; там виден след фокуса (рамка или тень)
      const reset = page.getByRole("button", { name: "Сбросить фильтры" });
      let reached = false;
      for (let i = 0; i < 60 && !reached; i++) {
        await page.keyboard.press("Tab");
        reached = await reset.evaluate((el) => el === document.activeElement);
      }
      expect(reached, "Tab не дошёл до «Сбросить фильтры»").toBe(true);
      const mark = await reset.evaluate((el) => { const s = getComputedStyle(el); return { outline: s.outlineStyle !== "none" && parseFloat(s.outlineWidth) > 0, shadow: s.boxShadow !== "none" }; });
      expect(mark.outline || mark.shadow, "след фокуса не виден").toBe(true);
      await page.keyboard.press("Enter"); // кнопка работает с клавиатуры
      await expect(tovarVidno(page)).toBeVisible();
    });
  });
}
