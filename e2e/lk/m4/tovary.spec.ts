import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { test, expect, type BrowserContext, type Page, type Route } from "@playwright/test";
import { zaglushkiApi } from "../../../components/admin/magaziny/zaglushki";
import { DEFAULT_QUERY, type ListQuery } from "../../../components/admin/magaziny/model";

// Z3092 · задача плана Астры №156 (тип В, макет M4, состояние «tovary»): независимая e2e-проверка уже работающего экрана
// «Админ → Магазины → hoff.ru → Товары» (`/admin/magaziny/101`, `components/admin/magaziny/ProductsList.tsx`).
// Что проверяет: (1) права — ручки списка/фидов/CSV на снимке tests/fixtures/magaziny: владелец 200, без входа и с подделанной cookie 404; владелец видит «Скачать список (CSV)», сотрудник — нет; (2) действия состояния — поиск, три списка,
// «Состояние», сброс, «Ничего не найдено», вкладка «Фиды», ошибка списка с «Повторить»; (3) ширины 375/768/1600/1920 без горизонтальной прокрутки страницы;
// (4) доступность — у каждой кнопки/поля/ссылки есть имя, фокус виден; (5) по одному кадру на ширину — в папку отчёта M4_OUT/kadry.
// Данные ручек `/api/admin/magaziny/**` подменяются заглушкой по макету (`zaglushki.ts`, те же типы, что у настоящих ручек) — проверяется экран, а не снимок каталога.
// Подписи экрана — из состояния `tovary` макета M4 (`maket-vse/sverka-en-dannye/izvlecheno.json`, ключ `m4.states.tovary`); список подписей ниже сверен с ним.
// Окружение (без него файл пропускается — общий прогон CI не страдает): приложение с базой и входом по телефону, поднятое отдельно (изолированное, на cpu1):
//   приложение запускать с CATALOG_SNAPSHOT_DIR=<корень>/tests/fixtures/magaziny (проверка доступа идёт по настоящим ручкам, магазин 900001; M4_SNIMOK_MID — другой);
//   M4_BASE_URL — адрес приложения; M4_OWNER — «телефон:код» владельца (в ADMIN_PHONES, ADMIN_CODES и ADMIN_OWNER_PHONES); M4_STAFF — «телефон:код» сотрудника
//   (в ADMIN_PHONES и ADMIN_CODES, но не владельца; нет — проверка прав сотрудника пропускается); M4_OUT — папка отчёта (по умолчанию .data/e2e-lk-m4).
// Телефон и код в отчёты и кадры не попадают.

const BASE = process.env.M4_BASE_URL ?? "";
const OWNER = process.env.M4_OWNER ?? "";
const STAFF = process.env.M4_STAFF ?? "";
const OUT = process.env.M4_OUT ?? ".data/e2e-lk-m4";
const SHOP = 101; // hoff.ru — как в макете M4
const URL_SHOP = `/admin/magaziny/${SHOP}`;
const WIDTHS = [375, 768, 1600, 1920] as const;
// Настоящие ручки (не заглушка экрана) читают снимок каталога: приложение запускается с CATALOG_SNAPSHOT_DIR=tests/fixtures/magaziny, там магазин 900001 (hoff.ru).
// M4_SNIMOK_MID — другой номер магазина из снимка, если приложение поднято на другом.
const SNIMOK = process.env.M4_SNIMOK_MID ?? "900001";
const RUCHKI = [`/api/admin/magaziny`, `/api/admin/magaziny/${SNIMOK}/tovary`, `/api/admin/magaziny/${SNIMOK}/fidy`, `/api/admin/magaziny/${SNIMOK}/tovary.csv`];

test.describe.configure({ mode: "serial" });
test.skip(!BASE || !OWNER.includes(":"), "нет M4_BASE_URL / M4_OWNER — приложение со входом не поднято, экран не проверяется");

/** Подписи состояния `tovary` макета M4, которые обязаны быть на экране при живых данных (названия товаров и числа в макете условные — их не сверяем). */
const PODPISI = ["Товаров", "Активных", "В наличии", "Модель есть", "Годен", "Не годен", "Не нужна", "Путь в 3D", "Наличие"];
const PLACEHOLDER = "Название или артикул";

type Zapros = { q: string; fid: string; nalichie: string; sostoyanie: string; status: string; page: string };
const zapisi: Zapros[] = [];
let padenie = 0; // сколько ближайших запросов списка товаров ответить 500

async function vojti(context: BrowserContext, para: string): Promise<void> {
  const [phone, code] = para.split(":");
  const r = await context.request.post(`${BASE}/admin/enter`, { headers: { "content-type": "application/json", origin: new URL(BASE).origin }, data: { action: "verify", phone, code, kind: "perm" }, failOnStatusCode: false });
  expect(r.status(), "вход по телефону и постоянному коду").toBe(200);
}

/** Ручки экрана — заглушка по макету; считает запросы списка, умеет один раз ответить 500. */
async function podmenit(page: Page): Promise<void> {
  await page.route(/\/api\/admin\/magaziny(\/|$)/, async (route: Route) => {
    const url = new URL(route.request().url());
    const path = url.pathname.replace(/\/+$/, "");
    const json = (body: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (path.endsWith(".csv")) return route.fulfill({ status: 200, contentType: "text/csv", body: "id\n" });
    if (path === "/api/admin/magaziny") return json(await zaglushkiApi.magaziny());
    const m = /^\/api\/admin\/magaziny\/(\d+)\/(fidy|tovary)$/.exec(path);
    if (!m) return route.continue();
    if (m[2] === "fidy") return json(await zaglushkiApi.fidy(Number(m[1])));
    const p = url.searchParams;
    zapisi.push({ q: p.get("q") ?? "", fid: p.get("fid") ?? "", nalichie: p.get("nalichie") ?? "", sostoyanie: p.get("sostoyanie") ?? "", status: p.get("status") ?? "", page: p.get("page") ?? "" });
    if (padenie > 0) { padenie -= 1; return json({ error: "boom" }, 500); }
    const q: ListQuery = {
      ...DEFAULT_QUERY, q: p.get("q") ?? "", fid: p.get("fid") ?? "all", nalichie: (p.get("nalichie") ?? "all") as ListQuery["nalichie"],
      sostoyanie: (p.get("sostoyanie") ?? "all") as ListQuery["sostoyanie"], proverka: (p.get("status") ?? "all") as ListQuery["proverka"], page: Number(p.get("page") ?? "1"),
    };
    return json(await zaglushkiApi.tovary(Number(m[1]), q));
  });
}

const stroki = (page: Page) => page.locator('[aria-label="Товары магазина"] tbody tr, [aria-label="Товары магазина"] [role="row"]').filter({ has: page.locator("a[href*='/tovar/']") });
/** Выпадающий список фильтра: у NativeSelect имя задано через aria-label (aria-labelledby ссылается на сам список). */
const spisok = (page: Page, imya: string) => page.locator(`select[aria-label="${imya}"]`);
const kartochki = (page: Page) => page.locator("div.md\\:hidden a[href*='/tovar/']");

async function otkryt(page: Page, shirina: number): Promise<void> {
  await page.setViewportSize({ width: shirina, height: shirina < 700 ? 800 : 900 });
  zapisi.length = 0;
  await podmenit(page);
  const r = await page.goto(`${BASE}${URL_SHOP}`, { waitUntil: "domcontentloaded" });
  expect(r?.status(), "экран магазина открывается").toBe(200);
  await expect(page.getByRole("heading", { name: "hoff.ru" })).toBeVisible({ timeout: 45_000 }); // dev-сборка первый раз компилирует страницу
  await expect(shirina >= 768 ? stroki(page).first() : kartochki(page).first()).toBeVisible({ timeout: 30_000 });
}

test.beforeEach(async ({ context }) => { await context.clearCookies(); });

test("права: без входа экрана и ручек нет (404), владелец на тех же адресах получает 200", async ({ page, context }) => {
  const r = await page.goto(`${BASE}${URL_SHOP}`, { waitUntil: "domcontentloaded" });
  expect(r?.status(), "страница без входа").toBe(404);
  await expect(page.getByText("hoff.ru")).toHaveCount(0);
  const status = async (url: string) => (await context.request.get(`${BASE}${url}`, { failOnStatusCode: false })).status();
  // Положительный контроль: сперва владелец на этих адресах получает 200 — иначе «404 без входа» ничего не доказывает (магазина нет в снимке → 404 при любом входе).
  await vojti(context, OWNER);
  for (const url of RUCHKI) expect(await status(url), `${url} у владельца: снимок каталога подключён? (CATALOG_SNAPSHOT_DIR=tests/fixtures/magaziny, магазин ${SNIMOK})`).toBe(200);
  // Те же адреса без входа и с подделанной cookie — 404.
  await context.clearCookies();
  for (const url of RUCHKI) expect(await status(url), `${url} без входа`).toBe(404);
  await context.addCookies([{ name: "lk_admin", value: `1800000000000.${"0".repeat(64)}`, url: BASE }]);
  for (const url of RUCHKI) expect(await status(url), `${url} с подделанной cookie`).toBe(404);
});

test("права: владелец видит «Скачать список (CSV)» с теми же фильтрами, сотрудник — нет", async ({ page, context }) => {
  await vojti(context, OWNER);
  await otkryt(page, 1600);
  const csv = page.getByRole("link", { name: "Скачать список (CSV)" });
  await expect(csv).toBeVisible();
  await expect(csv).toHaveAttribute("href", `/api/admin/magaziny/${SHOP}/tovary.csv`);
  await spisok(page, "Наличие").selectOption("есть");
  await expect(csv).toHaveAttribute("href", /tovary\.csv\?.*nalichie=/);
  test.skip(!STAFF.includes(":"), "нет M4_STAFF — права сотрудника не проверяются");
  await context.clearCookies();
  await vojti(context, STAFF);
  await otkryt(page, 1600);
  await expect(page.getByRole("link", { name: "Скачать список (CSV)" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Скачать список (CSV)" })).toHaveCount(0);
});

test("состояние «Товары»: подписи макета, таблица, 50 строк на странице", async ({ page, context }) => {
  await vojti(context, OWNER);
  await otkryt(page, 1600);
  for (const t of ["Товары", "Фиды"]) await expect(page.getByRole("tab", { name: new RegExp("^" + t) }), `вкладка «${t}»`).toBeVisible(); // у вкладки в подписи ещё и число
  for (const t of PODPISI) await expect(page.getByText(t, { exact: true }).first(), `подпись «${t}»`).toBeVisible();
  await expect(page.getByPlaceholder(PLACEHOLDER)).toBeVisible();
  for (const [metka, znachenie] of [["Фид", "Фид: все"], ["Наличие", "Наличие: все"], ["Проверка", "Проверка: все"]] as const) {
    await expect(spisok(page, metka).locator("option:checked"), `список «${metka}»`).toHaveText(znachenie);
  }
  await expect(stroki(page)).toHaveCount(50);
  for (const h of ["Товар", "Наличие", "Путь в 3D", "3D"]) await expect(page.locator('[aria-label="Товары магазина"]').getByText(h, { exact: true }).first(), `колонка «${h}»`).toBeVisible();
  expect(zapisi[0], "первый запрос списка — без фильтров").toMatchObject({ q: "", nalichie: "", sostoyanie: "", status: "", page: "1" });
});

test("действия: поиск, списки, «Состояние», сброс, «Ничего не найдено»", async ({ page, context }) => {
  await vojti(context, OWNER);
  await otkryt(page, 1600);

  await page.getByPlaceholder(PLACEHOLDER).fill("Кресло");
  await expect.poll(() => zapisi.at(-1)?.q).toBe("Кресло");
  await expect.poll(() => stroki(page).filter({ hasNotText: "Кресло" }).count(), "в списке остались товары не по поиску").toBe(0);
  await expect(stroki(page).first()).toContainText("Кресло");

  await spisok(page, "Наличие").selectOption("нет");
  await expect.poll(() => zapisi.at(-1)?.nalichie).toBe("нет");
  await page.locator('[aria-label="Состояние"]').getByText("Не годен", { exact: true }).click();
  await expect.poll(() => zapisi.at(-1)?.sostoyanie).toBe("ne_goden");
  await expect(page.getByText("Ничего не найдено")).toBeVisible();
  await expect(page.getByTestId("tovarov-net-podskazka")).toContainText("Сбросьте фильтры");

  await page.getByRole("button", { name: "Сбросить фильтры" }).click();
  await expect.poll(() => zapisi.at(-1)).toMatchObject({ q: "", nalichie: "", sostoyanie: "", status: "" });
  await expect(page.getByPlaceholder(PLACEHOLDER)).toHaveValue("");
  await expect(stroki(page)).toHaveCount(50);
  await expect(page.getByText("Ничего не найдено")).toHaveCount(0);

  await spisok(page, "Проверка").selectOption({ index: 1 });
  await expect.poll(() => zapisi.at(-1)?.status).not.toBe("");
});

test("действия: вкладка «Фиды», возврат на «Товары»; ошибка списка и «Повторить»", async ({ page, context }) => {
  await vojti(context, OWNER);
  await otkryt(page, 1600);
  await page.getByRole("tab", { name: /Фиды/ }).click();
  await expect(page).toHaveURL(/\?tab=fidy$/);
  await expect(page.getByTestId("fid-pravilo")).toBeVisible();
  await expect(page.locator('[aria-label="Фиды магазина"]')).toBeVisible();
  await page.getByRole("tab", { name: /Товары/ }).click();
  await expect(page).not.toHaveURL(/tab=fidy/);
  await expect(stroki(page).first()).toBeVisible();

  padenie = 1; // следующий запрос списка — 500
  await page.getByPlaceholder(PLACEHOLDER).fill("Люстра");
  const oshibka = page.getByRole("alert").filter({ hasText: "Не удалось обновить" }); // у Next есть ещё свой невидимый role=alert (объявление смены страницы) — берём только наш
  await expect(oshibka).toBeVisible(); // старый список остаётся, над ним — «Повторить»
  await oshibka.getByRole("button", { name: "Повторить" }).click();
  await expect(oshibka).toHaveCount(0);
  await expect.poll(() => stroki(page).filter({ hasNotText: "Люстра" }).count(), "после «Повторить» список не по поиску").toBe(0);
  await expect(stroki(page).first()).toContainText("Люстра");
});

for (const w of WIDTHS) {
  test(`ширина ${w}: без горизонтальной прокрутки страницы, кадр`, async ({ page, context }, testInfo) => {
    await vojti(context, OWNER);
    await otkryt(page, w);
    const m = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, inner: window.innerWidth, body: document.body.scrollWidth }));
    expect(m.scroll, `ширина ${w}: страница шире окна (${m.scroll} > ${m.inner})`).toBeLessThanOrEqual(m.inner + 1);
    expect(m.body, `ширина ${w}: содержимое шире окна`).toBeLessThanOrEqual(m.inner + 1);
    if (w < 768) { await expect(page.locator('[aria-label="Товары магазина"]')).toBeHidden(); expect(await kartochki(page).count()).toBeGreaterThan(0); }
    else await expect(page.locator('[aria-label="Товары магазина"]')).toBeVisible();
    await expect(page.getByTestId("tablica-listaetsya")).toBeVisible({ visible: w >= 768 && w < 1024 });
    // На кадре должен быть сам список товаров, а не первый экран с шапкой и фильтрами: прокручиваем к началу списка (на телефоне — карточки, от 768 — таблица)
    // и проверяем, что первая строка (карточка) и сама область списка действительно попали в окно.
    const pervaya = w >= 768 ? stroki(page).first() : kartochki(page).first();
    const oblast = w >= 768 ? page.locator('[aria-label="Товары магазина"]') : page.locator("div.md\\:hidden").filter({ has: page.locator("a[href*='/tovar/']") }).first();
    await oblast.evaluate((el) => el.scrollIntoView({ block: "start" }));
    // Липкая шапка (на телефоне — «RemLab Админ» и полоса разделов, ~130 px) не должна закрывать первую строку: прокручиваем на её высоту + запас выше начала списка.
    const shapka = await page.evaluate(() => {
      let niz = 0;
      document.querySelectorAll("header, nav").forEach((e) => {
        const cs = getComputedStyle(e);
        const r = e.getBoundingClientRect();
        if ((cs.position === "sticky" || cs.position === "fixed") && r.height > 0 && r.width >= window.innerWidth * 0.9 && r.top <= 1) niz = Math.max(niz, r.bottom);
      });
      return niz;
    });
    await page.evaluate((dy) => window.scrollBy(0, -dy), Math.max(72, shapka + 16));
    // По вертикали первая строка целиком в окне (по горизонтали на 768 таблица листается внутри своей области — подсказка «таблица листается», поэтому ширину не требуем).
    const okno = await page.evaluate(() => window.innerHeight);
    const kor = (await pervaya.boundingBox())!;
    expect(kor.y, `ширина ${w}: первая строка списка выше верхнего края кадра или под липкой шапкой (y=${Math.round(kor.y)}, низ шапки ${Math.round(shapka)})`).toBeGreaterThanOrEqual(shapka);
    expect(kor.y + kor.height, `ширина ${w}: первая строка списка ниже нижнего края кадра (низ=${Math.round(kor.y + kor.height)}, окно ${okno})`).toBeLessThanOrEqual(okno);
    await expect(pervaya, `ширина ${w}: первая строка списка видна на кадре (хоть частью по ширине)`).toBeInViewport();
    // На телефоне (карточки, без внутренней прокрутки) первая карточка целиком по ширине в окне: не левее края и не шире окна.
    if (w < 768) {
      const inner = await page.evaluate(() => window.innerWidth);
      expect(kor.x, `ширина ${w}: первая карточка левее левого края окна (x=${Math.round(kor.x)})`).toBeGreaterThanOrEqual(0);
      expect(kor.x + kor.width, `ширина ${w}: первая карточка шире окна (правый край ${Math.round(kor.x + kor.width)} > ${inner})`).toBeLessThanOrEqual(inner);
    }
    const papka = join(OUT, "kadry");
    mkdirSync(papka, { recursive: true });
    const fajl = join(papka, `tovary-${w}.png`);
    await page.screenshot({ path: fajl, fullPage: false });
    await testInfo.attach(`tovary-${w}`, { path: fajl, contentType: "image/png" });
  });
}

test("доступность: у кнопок, ссылок и полей есть имя, фокус виден, Tab доходит до поиска", async ({ page, context }) => {
  await vojti(context, OWNER);
  await otkryt(page, 1600);
  const bezImeni = await page.evaluate(() => {
    const out: string[] = [];
    const imya = (el: Element): string => {
      const lab = el.getAttribute("aria-labelledby");
      const byId = lab ? lab.split(/\s+/).map((i) => document.getElementById(i)?.textContent ?? "").join(" ") : "";
      const html = el as HTMLInputElement;
      const label = html.labels ? Array.from(html.labels).map((l) => l.textContent ?? "").join(" ") : "";
      return (el.getAttribute("aria-label") ?? byId ?? "").trim() || label.trim() || (el.textContent ?? "").trim() || (el.getAttribute("title") ?? "").trim();
    };
    document.querySelectorAll("button, a[href], input:not([type=hidden]), select, [role=tab], [role=button]").forEach((el) => {
      const r = (el as HTMLElement).getBoundingClientRect();
      if (r.width === 0 || r.height === 0 || getComputedStyle(el).visibility === "hidden") return;
      if (!imya(el)) out.push(`${el.tagName.toLowerCase()}${el.className ? "." + String(el.className).split(" ")[0] : ""}`);
    });
    return out;
  });
  expect(bezImeni, `без имени для чтения с экрана: ${bezImeni.join(", ")}`).toEqual([]);

  const poisk = page.getByPlaceholder(PLACEHOLDER);
  let dostigli = false;
  for (let i = 0; i < 40 && !dostigli; i++) {
    await page.keyboard.press("Tab");
    dostigli = await poisk.evaluate((el) => el === document.activeElement);
  }
  expect(dostigli, "Tab доходит до поля поиска за 40 нажатий").toBe(true);
  const kontur = await poisk.evaluate((el) => {
    // у поля фокус рисует либо оно само, либо обёртка с кольцом (untitledui) — смотрим сам элемент и трёх ближайших предков
    for (let n: Element | null = el, k = 0; n && k < 4; n = n.parentElement, k++) {
      const s = getComputedStyle(n);
      if ((s.outlineStyle !== "none" && parseFloat(s.outlineWidth) > 0) || (s.boxShadow !== "none" && /\d/.test(s.boxShadow))) return true;
    }
    return false;
  });
  expect(kontur, "у поля с фокусом виден контур или кольцо").toBe(true);
  // кнопка-вкладка и выпадающие списки доступны с клавиатуры: Tab дальше доходит до «Фид»
  await page.keyboard.press("Tab");
  await expect(spisok(page, "Фид")).toBeFocused();
});
