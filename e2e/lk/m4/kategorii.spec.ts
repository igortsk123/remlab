// Z3094 (план Астры №159, тип В, M4 «Магазины, товары, фиды», состояние kategorii макета): независимая проверка УЖЕ РАБОТАЮЩЕГО экрана
// «Магазин» (`/admin/magaziny/<mid>`, вкладка «Товары»). Код экрана не менялся.
//
// Что проверяет: права (кто видит экран, кто — кнопку «Скачать список (CSV)»), действия (поиск, сброс, вкладки с клавиатуры),
// четыре ширины без горизонтальной прокрутки страницы (кадр на каждую — в `E2E_KADRY_DIR`), доступность (название у каждого
// управляющего элемента, фокус виден и ходит по экрану).
//
// Чего НЕТ в коде (поэтому test.fixme внизу): панели «Категории» из макета (дерево: все товары, диваны, кресла, столы → обеденные,
// журнальные; счётчики; выбор категории). `git grep -i категори` по `components/admin/magaziny`, `lib/admin/magaziny`, `contracts/magaziny.ts`
// и `app/admin/(kabinet)/magaziny` — пусто, в снимке каталога у товара только `rol` (диван/кресло/…), дерева категорий нет.
//
// Z4393: сервер у файла СВОЙ (общий помощник `../support/own-server.ts`, Z4330): на СВОЕЙ пустой базе со схемой `db/init` (нужна таблица `admin_revoked_sessions` — «вошёл ли ещё»),
// с выдуманными ключом и телефонами, снимком каталога `tests/fixtures/magaziny` и самоуборкой (сервер гасится, база удаляется). Нужна только `TEST_DATABASE_URL`
// (сервер Postgres, где можно создавать базы): без неё файл пропускается целиком, с ней — РАБОТАЕТ, а не пропускается. Запуск на cpu1 (`bash ~/remlab-logs/na-azure …`):
//   E2E_KADRY_DIR=<папка для кадров> pnpm exec playwright test e2e/lk/m4/kategorii.spec.ts
// Ключ и телефоны — выдуманные, только для этого прогона; настоящих ключей и данных здесь нет.

import { expect as baseExpect, test as base, type BrowserContext, type Page } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { ADMIN_COOKIE, signAdminToken } from "../../../lib/admin/session";
import { ADMIN_PHONE_DIGITS, skipWithoutDb, startOwnServer, type OwnServer } from "../support/own-server";

const MID = 900001; // hoff.ru из tests/fixtures/magaziny (CATALOG_SNAPSHOT_DIR)
const SHOP = `/admin/magaziny/${MID}`;
// телефоны в cookie — НОРМАЛИЗОВАННЫЕ (11 цифр, как `normalizePhone`): иначе маска «***» и владельца от сотрудника не отличить; в ADMIN_PHONES — с «+»
const OWNER_PHONE = "79000000001";
const STAFF_PHONE = "79000000002";
const WIDTHS = [375, 768, 1600, 1920] as const;
const KADRY = process.env.E2E_KADRY_DIR ?? path.join("test-results", "lk-m4-kategorii");

skipWithoutDb();
// свой сервер файла: ключ подписи входа — выдуманный (сервер и проверка подписывают одним и тем же); в ADMIN_PHONES — и вход помощника (он входит своей парой)
const KEY = "m4-kategorii-test-only-own-key-0123456789abcdef";
const ENV = { TRIAL_OWN_KEY: KEY, NODE_ENV: "test" } as NodeJS.ProcessEnv;   // для подписи входа в проверке (тип ProcessEnv требует NODE_ENV)
let server: OwnServer | undefined;
// страницы и запросы идут на свой сервер файла; поднимается при первом тесте работника (beforeAll для этого рано: адрес нужен уже при создании страницы), гасится в afterAll
const test = base.extend({
  baseURL: async ({}, provide) => {
    server ??= await startOwnServer({
      tag: "m4kateg",
      env: { TRIAL_OWN_KEY: KEY, ADMIN_PHONES: `+${ADMIN_PHONE_DIGITS},+${OWNER_PHONE},+${STAFF_PHONE}`, ADMIN_OWNER_PHONES: `+${OWNER_PHONE}`, CATALOG_SNAPSHOT_DIR: path.resolve("tests/fixtures/magaziny") },
    });
    await provide(server.baseURL);
  },
});
test.afterAll(async () => { await server?.stop(); });

// сервер на cpu1 отвечает не мгновенно, когда рядом идут другие проверки: ждём дольше, чем 5 с по умолчанию
const expect = baseExpect.configure({ timeout: 15_000 });

test.describe("M4 · магазин · состояние kategorii (Z3094)", () => {
  test.describe.configure({ timeout: 60_000 });
  const vojti = async (context: BrowserContext, baseURL: string | undefined, phone: string) => {
    const token = signAdminToken(Date.now(), ENV, phone);
    expect(token, "вход не подписан: TRIAL_OWN_KEY короче 32 знаков").toBeTruthy();
    await context.addCookies([{ name: ADMIN_COOKIE, value: token!, url: baseURL! }]);
  };
  const otkryt = async (page: Page, url = SHOP) => {
    await page.goto(url);
    await expect(page.getByRole("heading", { name: "hoff.ru" })).toBeVisible();
    await expect(page.getByText("Загружаем товары…")).toHaveCount(0);
    // от 768 — таблица (роль grid), на телефоне она скрыта и вместо неё карточки с теми же товарами
    if ((page.viewportSize()?.width ?? 0) >= 768) await expect(page.getByRole("grid", { name: "Товары магазина" })).toBeVisible();
    else await expect(page.getByRole("link", { name: /Монреаль/ }).first()).toBeVisible(); // на телефоне товар — карточка-ссылка с названием в подписи; скрытая таблица в роли не считается
  };
  // строки данных таблицы «Товары магазина» (react-aria: роль grid, ячейки gridcell)
  const strokTablicy = (page: Page) => page.getByRole("grid", { name: "Товары магазина" }).getByRole("row").filter({ has: page.getByRole("gridcell") });

  // ───── права ─────
  test("права: без входа экран и ручка списка магазинов — «нет такой страницы» (404)", async ({ browser, baseURL }) => {
    const ctx = await browser.newContext({ baseURL });
    try {
      for (const url of [SHOP, "/admin/magaziny", "/api/admin/magaziny"]) {
        const r = await ctx.request.get(url);
        expect(r.status(), url).toBe(404);
      }
    } finally { await ctx.close(); }
  });

  test("права: подделанная и просроченная cookie входа — 404", async ({ browser, baseURL }) => {
    const good = signAdminToken(Date.now(), ENV, STAFF_PHONE)!;
    const forged = good.slice(0, -4) + (good.endsWith("0000") ? "1111" : "0000"); // подпись испорчена
    const expired = signAdminToken(Date.now() - 3 * 60 * 60 * 1000, ENV, STAFF_PHONE)!; // выдана 3 ч назад, живёт 2 ч
    for (const [name, value] of [["подделана", forged], ["просрочена", expired]] as const) {
      const ctx = await browser.newContext({ baseURL });
      try {
        await ctx.addCookies([{ name: ADMIN_COOKIE, value, url: baseURL! }]);
        const r = await ctx.request.get(SHOP);
        expect(r.status(), `cookie ${name}`).toBe(404);
      } finally { await ctx.close(); }
    }
  });

  test("права: сотрудник видит список товаров, но кнопки «Скачать список (CSV)» у него нет", async ({ page, context, baseURL }) => {
    await vojti(context, baseURL, STAFF_PHONE);
    await page.setViewportSize({ width: 1600, height: 900 });
    await otkryt(page);
    expect(await strokTablicy(page).count()).toBeGreaterThan(0);
    await expect(page.getByTestId("csv")).toHaveCount(0);
    await expect(page.getByRole("link", { name: "Скачать список (CSV)" })).toHaveCount(0);
  });

  test("права: владелец видит кнопку «Скачать список (CSV)» со ссылкой на выгрузку этого магазина", async ({ page, context, baseURL }) => {
    await vojti(context, baseURL, OWNER_PHONE);
    await page.setViewportSize({ width: 1600, height: 900 });
    await otkryt(page);
    const csv = page.getByTestId("csv").getByRole("link", { name: "Скачать список (CSV)" });
    await expect(csv).toBeVisible();
    expect(await csv.getAttribute("href")).toContain(String(MID));
  });

  // ───── действия ─────
  test("действия: поиск сужает список до совпавших строк, очистка возвращает весь список", async ({ page, context, baseURL }) => {
    await vojti(context, baseURL, STAFF_PHONE);
    await page.setViewportSize({ width: 1600, height: 900 });
    await otkryt(page);
    const vse = await strokTablicy(page).count();
    expect(vse).toBeGreaterThan(1);
    const pole = page.getByRole("textbox", { name: "Название или артикул" });
    await pole.fill("Монреаль");
    await expect.poll(() => strokTablicy(page).count()).toBeLessThan(vse);
    const n = await strokTablicy(page).count();
    expect(n).toBeGreaterThan(0);
    for (const t of await strokTablicy(page).allInnerTexts()) expect(t).toContain("Монреаль");
    await pole.fill("");
    await expect.poll(() => strokTablicy(page).count()).toBe(vse);
  });

  test("действия: поиск без совпадений — «Ничего не найдено» и кнопка сброса, после сброса список вернулся", async ({ page, context, baseURL }) => {
    await vojti(context, baseURL, STAFF_PHONE);
    await page.setViewportSize({ width: 1600, height: 900 });
    await otkryt(page);
    const vse = await strokTablicy(page).count();
    await page.getByRole("textbox", { name: "Название или артикул" }).fill("zzzz-нет-такого-товара");
    await expect(page.getByText("Ничего не найдено")).toBeVisible();
    await expect(page.getByTestId("tovarov-net-podskazka")).toContainText("Сбросьте фильтры");
    await page.getByRole("button", { name: /Сбросить/ }).click();
    await expect.poll(() => strokTablicy(page).count()).toBe(vse);
  });

  test("действия: вкладки «Товары» и «Фиды» переключаются стрелками с клавиатуры, адрес и таблица меняются", async ({ page, context, baseURL }) => {
    await vojti(context, baseURL, STAFF_PHONE);
    await page.setViewportSize({ width: 1600, height: 900 });
    await otkryt(page);
    const tovary = page.getByRole("tab", { name: /^Товары/ });
    const fidy = page.getByRole("tab", { name: /^Фиды/ });
    await tovary.focus();
    await page.keyboard.press("ArrowRight"); // фокус переходит на «Фиды», выбор — по Enter (так устроены вкладки, проверено разведкой)
    await expect(fidy).toBeFocused();
    await expect(tovary).toHaveAttribute("aria-selected", "true");
    await page.keyboard.press("Enter");
    await expect(fidy).toHaveAttribute("aria-selected", "true");
    await expect(page).toHaveURL(/tab=fidy/);
    await expect(page.getByRole("grid", { name: "Фиды магазина" }).or(page.getByRole("table", { name: "Фиды магазина" }))).toBeVisible();
    await page.keyboard.press("ArrowLeft");
    await expect(tovary).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(tovary).toHaveAttribute("aria-selected", "true");
    await expect(page).not.toHaveURL(/tab=fidy/);
    await expect(page.getByRole("grid", { name: "Товары магазина" })).toBeVisible();
  });

  // ───── четыре ширины ─────
  for (const w of WIDTHS) {
    test(`ширина ${w}: страница магазина без горизонтальной прокрутки, кадр сохранён`, async ({ page, context, baseURL }) => {
      await vojti(context, baseURL, OWNER_PHONE);
      await page.setViewportSize({ width: w, height: w <= 768 ? 1024 : 900 });
      await otkryt(page);
      await expect(page.getByTestId("csv")).toBeVisible();
      // на телефоне (<1024) таблица листается вбок внутри своей карточки — это задумано; сама страница вбок не едет
      const m = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth, bw: document.body.scrollWidth }));
      expect(m.sw, `scrollWidth страницы ${m.sw} > ширины окна ${m.cw}`).toBeLessThanOrEqual(m.cw);
      expect(m.bw, `scrollWidth body ${m.bw} > ширины окна ${m.cw}`).toBeLessThanOrEqual(m.cw);
      // ничто видимое не торчит правее окна (кроме внутренней прокрутки таблицы)
      const torchit = await page.evaluate(() => {
        const W = document.documentElement.clientWidth;
        const out: string[] = [];
        for (const el of Array.from(document.querySelectorAll<HTMLElement>("main *, h1, button, a, input, select"))) {
          const r = el.getBoundingClientRect();
          if (r.width === 0 || r.height === 0 || r.right <= W + 1) continue;
          let p: HTMLElement | null = el.parentElement, vnutri = false;
          while (p) { const o = getComputedStyle(p).overflowX; if (o === "auto" || o === "scroll" || o === "hidden") { vnutri = true; break; } p = p.parentElement; }
          if (!vnutri) out.push(`${el.tagName.toLowerCase()}${el.className ? "." + String(el.className).split(" ")[0] : ""} right=${Math.round(r.right)}`);
        }
        return out.slice(0, 5);
      });
      expect(torchit, `элементы правее окна ${w}: ${torchit.join("; ")}`).toEqual([]);
      mkdirSync(KADRY, { recursive: true });
      await page.screenshot({ path: path.join(KADRY, `kategorii-${w}.png`), fullPage: false });
    });
  }

  // ───── доступность ─────
  for (const w of [375, 1600] as const) {
    test(`доступность ${w}: у каждой кнопки, ссылки, поля и списка есть название`, async ({ page, context, baseURL }) => {
      await vojti(context, baseURL, OWNER_PHONE);
      await page.setViewportSize({ width: w, height: w <= 768 ? 1024 : 900 });
      await otkryt(page);
      const bez = await page.evaluate(() => {
        const nm = (el: HTMLElement): string => {
          const al = el.getAttribute("aria-label")?.trim(); if (al) return al;
          const lb = el.getAttribute("aria-labelledby"); if (lb) { const t = lb.split(/\s+/).map((i) => document.getElementById(i)?.textContent ?? "").join(" ").trim(); if (t) return t; }
          const labels = (el as HTMLInputElement).labels; if (labels && labels.length) { const t = Array.from(labels).map((l) => l.textContent ?? "").join(" ").trim(); if (t) return t; }
          // у поля и списка название — только подпись (текст пунктов списка названием не служит); у кнопки, ссылки, вкладки — ещё и текст внутри
          const pole = /^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName);
          return (pole ? "" : (el.textContent ?? "").trim()) || el.getAttribute("title")?.trim() || (el as HTMLInputElement).placeholder?.trim() || "";
        };
        const out: string[] = [];
        for (const el of Array.from(document.querySelectorAll<HTMLElement>("button, a[href], input:not([type=hidden]), select, textarea, [role=tab], [role=button], [role=link]"))) {
          const r = el.getBoundingClientRect(); if (r.width === 0 || r.height === 0) continue;
          if (!nm(el)) out.push(`${el.tagName.toLowerCase()}[role=${el.getAttribute("role") ?? ""}] ${el.outerHTML.slice(0, 90)}`);
        }
        return out;
      });
      expect(bez, `без названия: ${bez.join(" | ")}`).toEqual([]);
      // названия, по которым поле находит читалка экрана: без подписи поле «Фид» теряет имя (проверено поломкой М3)
      await expect(page.getByRole("textbox", { name: "Название или артикул" })).toBeVisible();
      for (const n of ["Фид", "Наличие", "Проверка"]) await expect(page.getByRole("combobox", { name: n }), `список «${n}»`).toBeVisible();
      await expect(page.getByRole("tablist", { name: "Разделы магазина" })).toBeVisible();
    });
  }

  test("доступность: Tab ходит по экрану, на каждом шаге фокус виден (контур), у элемента есть название", async ({ page, context, baseURL }) => {
    await vojti(context, baseURL, OWNER_PHONE);
    await page.setViewportSize({ width: 1600, height: 900 });
    await otkryt(page);
    await page.locator("body").click({ position: { x: 5, y: 5 } });
    const sled: string[] = [];
    const plokho: string[] = [];
    for (let i = 0; i < 14; i++) {
      await page.keyboard.press("Tab");
      const s = await page.evaluate(() => {
        const el = document.activeElement as HTMLElement | null;
        if (!el || el === document.body) return null;
        const cs = getComputedStyle(el), r = el.getBoundingClientRect();
        const kontur = (cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) > 0) || (cs.boxShadow && cs.boxShadow !== "none");
        const nazv = (el.getAttribute("aria-label") || (el.textContent ?? "").trim() || (el as HTMLInputElement).placeholder || "").slice(0, 40);
        return { tag: el.tagName.toLowerCase(), nazv, kontur: !!kontur, vidno: r.width > 0 && r.height > 0 };
      });
      if (!s) { plokho.push(`шаг ${i + 1}: фокус на body`); continue; }
      sled.push(`${s.tag}:${s.nazv}`);
      if (!s.vidno) plokho.push(`шаг ${i + 1}: ${s.tag} «${s.nazv}» без размера`);
      if (!s.kontur) plokho.push(`шаг ${i + 1}: ${s.tag} «${s.nazv}» без контура фокуса`);
      if (!s.nazv) plokho.push(`шаг ${i + 1}: ${s.tag} без названия`);
    }
    expect(new Set(sled).size, `Tab застрял: ${sled.join(" → ")}`).toBeGreaterThanOrEqual(6);
    expect(plokho, `${plokho.join(" | ")}; путь: ${sled.join(" → ")}`).toEqual([]);
  });

  // ───── что в макете есть, а в коде нет ─────
  test("расхождение с макетом зафиксировано: панели «Категории» на экране магазина пока нет (когда появится — снять fixme ниже и убрать этот тест)", async ({ page, context, baseURL }) => {
    await vojti(context, baseURL, OWNER_PHONE);
    await page.setViewportSize({ width: 1600, height: 900 });
    await otkryt(page);
    await expect(page.getByRole("heading", { name: "Категории" })).toHaveCount(0);
    await expect(page.getByRole("tree")).toHaveCount(0);
  });

  test.fixme("kategorii: дерево «Категории» (все товары → диваны, кресла, столы → обеденные, журнальные), выбор категории сужает список, счётчики сходятся — НЕТ в коде: панели категорий нет (git grep пусто), в снимке каталога у товара только rol; нужна задача Б по состоянию kategorii", async () => {
    // тело — когда панель появится: открыть магазин, выбрать «Журнальные», строки = товары категории, счётчик = число строк, «Все товары» возвращает полный список
  });
});
