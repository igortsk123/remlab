import { createRequire } from "node:module";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";

// М4 «Магазины», состояние `fid` (карточка фида; Z3100, план Астры №168, тип В — независимая проверка уже работающего экрана `/admin/magaziny/[shop]/fid/[feed]`).
// Состояния и подписи — из `maket-vse/sverka-en-dannye/izvlecheno.json` (ключ m4, состояние fid): «‹ магазин», «Основной фид», «Карантин», строки «Адрес», «Следующий запуск»,
// «Файл фида», «Последний запуск», «Последний успешный», «Наличие в фиде», «Товары фида ›», график «Принято по дням», пунктир — порог карантина.
// Две части.
//  1) Экран в браузере: настоящий `FeedView` с заглушкой ответов `zaglushkiApi` (данные по макету, магазин hoff.ru — карантин, 12 480 из 16 774). Собирается тут же
//     (esbuild → JS, настоящий Tailwind проекта → CSS) и отдаётся по адресу-пустышке — ни база, ни вход, ни снимок каталога не нужны (как e2e/lk-hint.spec.ts).
//  2) Права: на настоящем сервере без входа владельца — страница и ручки 404 (раздел «Админ» не выдаёт, что он есть). Вид экрана с входом владельца на тестовой базе
//     получить нельзя без выдуманных данных (нужны ключ владельца и снимок каталога) — `test.fixme` ниже, причина там же.
// Расхождения макета и экрана (в отчёте сдачи, не в проверках): макет «Принято 12 480 из 16 774 — 74 % от прошлого» и «принять вручную нельзя» — на экране строка
// «12 480 из 16 774 (74 %) · ниже 70 % · каталог не тронут», без слов про ручную приёмку (кнопки «Принять всё равно» нет: владелец TG 870).

const need = createRequire(path.join(process.cwd(), "package.json"));
const BASE = "http://fid.test";
const MID = 101;
const FEED = "101-1";
const WIDTHS = [375, 768, 1600, 1920] as const;

const ENTRY = `
import { createRoot } from "react-dom/client";
import { FeedView } from "@/components/admin/magaziny/FeedView";
import { zaglushkiApi } from "@/components/admin/magaziny/zaglushki";
const api = {
  ...zaglushkiApi,
  fidy: async (mid) => {
    const r = await zaglushkiApi.fidy(mid);
    // состояние макета fid: карантин, принято 12 480 из 16 774 (74 %), порог 70 %, наличие в фиде — нет данных
    return { ...r, fidy: r.fidy.map((f) => ({ ...f, itog: "shrunk", karantin: true, prinyato: 12480, vzyato: 12480, bylo: 16774, dolya_pct: 74, porog_pct: 70 })) };
  },
};
createRoot(document.getElementById("root")).render(
  <div data-celi44 className="contents"><main className="p-4 md:p-8"><FeedView mid={${MID}} feedId={${JSON.stringify(FEED)}} api={api} /></main></div>,
);
`;
const CSS_IN = `@import "../styles/uui/globals.css";\n@import "../styles/brand.css";\n@source "../components/admin/magaziny";\n@source "../components/base";\n`;

type Bundle = { js: string; css: string };
let bundle: Promise<Bundle> | null = null;
function sobrat(): Promise<Bundle> {
  bundle ??= (async () => {
    const cwd = process.cwd();
    const esbuild = need("esbuild") as typeof import("esbuild");
    const built = await esbuild.build({
      stdin: { contents: ENTRY, loader: "tsx", resolveDir: cwd, sourcefile: "m4-fid-entry.tsx" },
      bundle: true, write: false, format: "iife", platform: "browser", jsx: "automatic", minify: true, logLevel: "silent",
      define: { "process.env.NODE_ENV": '"production"', "process.env": "{}" }, alias: { "@": cwd },
    });
    const twPath = need.resolve("@tailwindcss/postcss");
    // postcss — не прямая зависимость проекта (приходит с @tailwindcss/postcss): берём его оттуда же, где лежит плагин
    const postcss = createRequire(twPath)("postcss") as (plugins: unknown[]) => { process(css: string, o: { from: string }): Promise<{ css: string }> };
    const tw = need("@tailwindcss/postcss") as () => unknown;
    const out = await postcss([tw()]).process(CSS_IN, { from: path.join(cwd, "e2e", "m4-fid.css") });
    return { js: built.outputFiles[0]!.text, css: out.css };
  })();
  return bundle;
}

const NEXT_PAGE = `<!doctype html><html lang="ru"><head><meta charset="utf-8"></head><body><h1 id="stub">stub</h1></body></html>`;
async function otkryt(page: Page) {
  const b = await sobrat();
  await page.route(`${BASE}/**`, (route) => {
    const p = new URL(route.request().url()).pathname;
    if (p === "/b.js") return route.fulfill({ contentType: "text/javascript", body: b.js });
    if (p === "/b.css") return route.fulfill({ contentType: "text/css", body: b.css });
    if (p === `/admin/magaziny/${MID}/fid/${FEED}`) {
      return route.fulfill({ contentType: "text/html", body: `<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><link rel="stylesheet" href="/b.css"></head><body><div id="root"></div><script src="/b.js"></script></body></html>` });
    }
    return route.fulfill({ contentType: "text/html", body: NEXT_PAGE });   // переходы по ссылкам: проверяем адрес, а не чужую страницу
  });
  await page.goto(`${BASE}/admin/magaziny/${MID}/fid/${FEED}`);
  await page.getByRole("heading", { level: 1, name: "Основной фид" }).waitFor();
}

test.describe("М4 · fid: экран фида", () => {
  test("состав: заголовок, статус, строки, график — как в состоянии fid макета", async ({ page }) => {
    await otkryt(page);
    await expect(page.getByRole("heading", { level: 1, name: "Основной фид" })).toBeVisible();
    await expect(page.getByText("Карантин", { exact: true }).first()).toBeVisible();
    for (const label of ["Адрес", "Следующий запуск", "Файл фида", "Последний запуск", "Последний успешный", "Наличие в фиде", "Товары фида"]) {
      await expect(page.getByText(label, { exact: true }), label).toBeVisible();
    }
    await expect(page.getByRole("heading", { level: 2, name: /Принято товаров по дням/ })).toBeVisible();
    await expect(page.getByRole("list", { name: "Принято товаров по дням" }).getByRole("listitem")).toHaveCount(30);
    // «Наличие в фиде» у hoff.ru — нет данных (не 0)
    await expect(page.getByText("нет данных").first()).toBeVisible();
    // карантин: понятно сказано, что каталог не тронут; числа — те же, что в макете (12 480 из 16 774, 74 %)
    const note = page.getByRole("status").filter({ hasText: "каталог не тронут" });
    await expect(note).toBeVisible();
    await expect(note).toContainText("12 480");
    await expect(note).toContainText("16 774");
    await expect(note).toContainText("74 %");
    // порог карантина подписан числом: 70 % от 16 774 = 11 742
    await expect(page.getByText("порог — 11 742")).toBeVisible();
  });

  test("действия: «Товары фида» ведёт к товарам этого фида; «назад» — к магазину; кнопки «Принять всё равно» нет", async ({ page }) => {
    await otkryt(page);
    const goods = page.getByRole("link", { name: /Товары фида/ });
    await expect(goods).toHaveAttribute("href", `/admin/magaziny/${MID}?fid=${FEED}`);
    const back = page.getByRole("link", { name: /hoff\.ru/ });
    await expect(back).toHaveAttribute("href", `/admin/magaziny/${MID}?tab=fidy`);
    await expect(page.getByRole("button", { name: /Принять всё равно/ })).toHaveCount(0);
    await expect(page.getByText("Принять всё равно")).toHaveCount(0);
    await goods.click();
    await expect(page).toHaveURL(`${BASE}/admin/magaziny/${MID}?fid=${FEED}`);
  });

  test("доступность: у каждой ссылки и кнопки есть имя; фокус с клавиатуры виден; график читается с экрана", async ({ page }) => {
    await otkryt(page);
    const bezImeni = await page.locator("a, button").evaluateAll((els) => els.filter((e) => !((e.getAttribute("aria-label") ?? "").trim() || (e.textContent ?? "").trim() || e.getAttribute("title"))).map((e) => e.outerHTML.slice(0, 120)));
    expect(bezImeni, "ссылки и кнопки без подписи").toEqual([]);
    // у каждого столбика графика есть подпись «дд.мм: принято N»
    const stolbiki = await page.getByRole("list", { name: "Принято товаров по дням" }).getByRole("listitem").evaluateAll((els) => els.map((e) => e.getAttribute("aria-label") ?? ""));
    expect(stolbiki).toHaveLength(30);
    for (const s of stolbiki) expect(s, s).toMatch(/^\d{2}\.\d{2}: принято [\d\s\u00a0]+$/);
    // Tab доходит до «назад» и до «Товары фида»; на сфокусированном есть видимая обводка
    const goods = page.getByRole("link", { name: /Товары фида/ });
    const viden = async (name: RegExp) => {
      const el = page.getByRole("link", { name });
      for (let i = 0; i < 40 && !(await el.evaluate((e) => e === document.activeElement)); i++) await page.keyboard.press("Tab");
      await expect(el, `фокус дошёл до «${name}»`).toBeFocused();
      const st = await el.evaluate((e) => { const c = getComputedStyle(e); return { w: parseFloat(c.outlineWidth), s: c.outlineStyle, sh: c.boxShadow }; });
      expect(st.s !== "none" && st.w > 0 || st.sh !== "none", `обводка фокуса у «${name}»: ${JSON.stringify(st)}`).toBe(true);
    };
    await page.locator("body").click({ position: { x: 1, y: 1 } });
    await viden(/hoff\.ru/);
    await viden(/Товары фида/);
    await expect(goods).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(`${BASE}/admin/magaziny/${MID}?fid=${FEED}`);
  });

  for (const w of WIDTHS) {
    test(`ширина ${w}: без горизонтальной прокрутки, всё видно, кадр в отчёт`, async ({ page }, testInfo) => {
      await page.setViewportSize({ width: w, height: 900 });
      await otkryt(page);
      const doc = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth, bw: document.body.scrollWidth }));
      expect(doc.sw, `страница шире окна: ${JSON.stringify(doc)}`).toBeLessThanOrEqual(doc.cw);
      expect(doc.bw).toBeLessThanOrEqual(doc.cw);
      // каждая строка и график целиком внутри окна
      for (const sel of ["[role=heading][aria-level='1']", "section.card", "[role=status]"]) {
        const r = await page.locator(sel).first().boundingBox();
        expect(r, sel).not.toBeNull();
        expect(r!.x, `${sel} слева`).toBeGreaterThanOrEqual(0);
        expect(r!.x + r!.width, `${sel} справа`).toBeLessThanOrEqual(w + 0.5);
      }
      await expect(page.getByRole("link", { name: /Товары фида/ })).toBeVisible();
      // таблица строк и график не обрезаны: карточка с `overflow-hidden` прячет лишнее молча, поэтому смотрим, что содержимое помещается в неё целиком
      const obrezano = await page.locator("div.overflow-hidden, section.card").evaluateAll((els) => els.filter((e) => e.scrollWidth > e.clientWidth + 1).map((e) => `${e.className.slice(0, 60)} ${e.scrollWidth}>${e.clientWidth}`));
      expect(obrezano, "содержимое карточки шире неё (обрезано)").toEqual([]);
      if (w <= 640) {
        // телефон: цели нажатия не меньше 44 px
        for (const name of [/Товары фида/, /hoff\.ru/]) {
          const r = (await page.getByRole("link", { name }).boundingBox())!;
          expect(r.height, `высота «${name}»`).toBeGreaterThanOrEqual(44);
        }
      }
      const png = await page.screenshot({ fullPage: true });
      await testInfo.attach(`m4-fid-${w}.png`, { body: png, contentType: "image/png" });
      await page.screenshot({ path: testInfo.outputPath(`m4-fid-${w}.png`), fullPage: true });
    });
  }
});

test.describe("М4 · fid: права (настоящий сервер)", () => {
  test("без входа владельца страница фида и ручки — 404: раздел «Админ» не выдаёт, что он есть", async ({ request }) => {
    const page = await request.get(`/admin/magaziny/${MID}/fid/${FEED}`, { maxRedirects: 0 });
    expect(page.status(), "страница фида").toBe(404);
    for (const url of [`/api/admin/magaziny`, `/api/admin/magaziny/${MID}/fidy`, `/api/admin/magaziny/${MID}/tovary`]) {
      const r = await request.get(url, { maxRedirects: 0 });
      expect(r.status(), url).toBe(404);
      expect(await r.text(), `${url}: тело ответа не выдаёт данных`).not.toMatch(/hoff|divan|фид/i);
    }
  });

  test("неправильный номер магазина без входа — тоже 404, а не 500", async ({ request }) => {
    // (битый «%» в адресе отсекает сам Next ответом 400 до нашего кода — это не проверка экрана, поэтому его здесь нет)
    for (const url of [`/admin/magaziny/abc/fid/${FEED}`, `/api/admin/magaziny/abc/fidy`]) {
      const r = await request.get(url, { maxRedirects: 0 });
      expect(r.status(), url).toBe(404);
    }
  });

  test.fixme("владелец со входом видит карточку фида на настоящих данных (и не-владелец с кабинетом партнёра — 404)", async () => {
    // Причина: на пустой тестовой базе нет ни ключа владельца (`/admin/vhod`), ни снимка каталога `magaziny.json` (CATALOG_SNAPSHOT_DIR) — состояние fid
    // получилось бы только на выдуманных данных, а задача это запрещает. Экран с данными макета проверен выше (часть 1); вход и снимок — отдельная задача директору.
  });
});
