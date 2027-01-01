import { createRequire } from "node:module";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";

// q70 «Проверка мешей», состояние `nenajdeno` (в макете — «Ничего не нашлось»: фильтр «брак» + магазин Divan.ru, кнопка «Сбросить фильтры»; Z3116, план Астры №369, тип В — независимая проверка
// уже работающего экрана `/lab/mesh-check`). Состав макета — `maket-vse/sverka-en-dannye/izvlecheno.json` (ключ q70, nenajdeno).
// Что есть на настоящем экране: у списка три фильтра «все / непроверенные / брак» (ссылки ?s=&f=) и пустой ответ по каждому — «Брака в этом разделе нет.», «Здесь всё проверено.»,
// «В этом разделе моделей пока нет.» (`MeshCheckBoard.EMPTY`). Магазина, строки поиска и кнопки «Сбросить фильтры» на экране нет — выход из пустого списка: ссылки «все» и разделы.
// Эти расхождения макета и кода — в отчёте сдачи (задача «довести до макета»), здесь проверяется то, что экран делает.
// Две части.
//  1) Экран в браузере: настоящий `MeshCheckBoard` без карточек (фильтр и раздел берутся из адреса страницы), собирается тут же (esbuild + настоящий Tailwind проекта), как e2e/lk/q70/spisok.spec.ts.
//  2) Права: на настоящем сервере без входа проверяющего — только форма «Код доступа»; пустой ответ тоже не раскрывает список (адрес с ?f=bad). Вход со списком из базы — `test.fixme`.

const need = createRequire(path.join(process.cwd(), "package.json"));
const BASE = "http://mesh.test";
const WIDTHS = [375, 768, 1600, 1920] as const;
const REVIEWER = "Проверяющий Тест";

const ENTRY = `
import { createRoot } from "react-dom/client";
import { MeshCheckBoard } from "@/components/lab/MeshCheckBoard";
import { MeshCheckReviewer } from "@/components/lab/MeshCheckReviewer";
import { countSections } from "@/lib/mesh-audit/sections";
// Всего в базе 3 карточки, все проверены «Ок» (значит «брака» нет) — страница раздела по фильтру пуста.
const rows = [{ role: "стул", checked: true }, { role: "диван", checked: true }, { role: "диван", checked: true }];
const counts = countSections(rows);
const q = new URLSearchParams(location.search);
const f = q.get("f") === "bad" || q.get("f") === "todo" ? q.get("f") : "all";
createRoot(document.getElementById("root")).render(
  <div className="bg-secondary">
    <MeshCheckReviewer>
      <MeshCheckBoard items={[]} counts={counts} section={q.get("s") ?? "divan"} filter={f} page={1} pages={1} modelUrls={{}} firstRank={1} seen={3} seenTotal={3} />
    </MeshCheckReviewer>
  </div>,
);
`;
const CSS_IN = `@import "../styles/uui/globals.css";\n@import "../styles/brand.css";\n@source "../components/lab";\n@source "../components/base";\n`;

type Bundle = { js: string; css: string };
let bundle: Promise<Bundle> | null = null;
function sobrat(): Promise<Bundle> {
  bundle ??= (async () => {
    const cwd = process.cwd();
    const esbuild = need("esbuild") as typeof import("esbuild");
    const built = await esbuild.build({
      stdin: { contents: ENTRY, loader: "tsx", resolveDir: cwd, sourcefile: "q70-nenajdeno-entry.tsx" },
      bundle: true, write: false, format: "iife", platform: "browser", jsx: "automatic", minify: true, logLevel: "silent",
      define: { "process.env.NODE_ENV": '"production"', "process.env": "{}" }, alias: { "@": cwd },
    });
    const twPath = need.resolve("@tailwindcss/postcss");
    const postcss = createRequire(twPath)("postcss") as (plugins: unknown[]) => { process(css: string, o: { from: string }): Promise<{ css: string }> };
    const tw = need("@tailwindcss/postcss") as () => unknown;
    const out = await postcss([tw()]).process(CSS_IN, { from: path.join(cwd, "e2e", "q70-nenajdeno.css") });
    return { js: built.outputFiles[0]!.text, css: out.css };
  })();
  return bundle;
}

async function otkryt(page: Page, query = "?s=divan&f=bad") {
  const b = await sobrat();
  await page.addInitScript((name) => localStorage.setItem("mesh-check-reviewer", name), REVIEWER);
  await page.route(`${BASE}/**`, async (route) => {
    const u = new URL(route.request().url());
    if (u.pathname === "/b.js") return route.fulfill({ contentType: "text/javascript", body: b.js });
    if (u.pathname === "/b.css") return route.fulfill({ contentType: "text/css", body: b.css });
    if (u.pathname === "/") {
      return route.fulfill({ contentType: "text/html", body: `<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><link rel="stylesheet" href="/b.css"></head><body><div id="root"></div><script src="/b.js"></script></body></html>` });
    }
    return route.fulfill({ contentType: "text/html", body: `<!doctype html><html><body><h1 id="stub">stub</h1></body></html>` });   // переходы по ссылкам: проверяем адрес
  });
  await page.goto(`${BASE}/${query}`);
  await page.getByRole("heading", { level: 1, name: "Проверка мешей" }).waitFor();
}

const filtr = (page: Page) => page.getByRole("group", { name: "Фильтр" });
const razdely = (page: Page) => page.getByRole("navigation", { name: "Разделы" });

test.describe("q70 · nenajdeno: пустой ответ по фильтру", () => {
  test("состав: «Брака в этом разделе нет.», итог и разделы на месте, ни одной карточки, листания нет", async ({ page }) => {
    await otkryt(page);
    await expect(page.getByText("Брака в этом разделе нет.")).toBeVisible();
    await expect(page.getByText(/проверено 3 из 3 · 100 %/).first()).toBeVisible();   // итог не врёт: всё проверено, брака нет
    await expect(page.getByRole("heading", { level: 2, name: /Диваны/ })).toContainText("проверено 2 из 2");
    await expect(razdely(page).getByRole("link", { name: /Диваны/ })).toHaveAttribute("aria-current", "page");
    await expect(filtr(page).getByRole("link", { name: "брак" })).toHaveAttribute("aria-current", "true");
    await expect(filtr(page).getByRole("link", { name: "все" })).not.toHaveAttribute("aria-current", /.+/);
    await expect(page.locator("section[data-sku]")).toHaveCount(0);
    await expect(page.locator("[data-testid=mesh-check-list]")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "✓ Ок" })).toHaveCount(0);
    await expect(page.getByRole("navigation", { name: "Страницы" })).toHaveCount(0);
    // пустая страница не выглядит сбоем: без слов «ошибка», «не удалось», «не найден»
    await expect(page.locator("body")).not.toContainText(/ошибк|не удалось|не найден/i);
  });

  test("тексты зависят от фильтра: «непроверенные» — «Здесь всё проверено.», «все» — «В этом разделе моделей пока нет.»", async ({ page }) => {
    await otkryt(page, "?s=divan&f=todo");
    await expect(page.getByText("Здесь всё проверено.")).toBeVisible();
    await expect(page.getByText("Брака в этом разделе нет.")).toHaveCount(0);
    await expect(filtr(page).getByRole("link", { name: "непроверенные" })).toHaveAttribute("aria-current", "true");
    await otkryt(page, "?s=divan");
    await expect(page.getByText("В этом разделе моделей пока нет.")).toBeVisible();
    await expect(filtr(page).getByRole("link", { name: "все" })).toHaveAttribute("aria-current", "true");
  });

  test("действия: из пустого списка выход — «все» и разделы; ссылки ведут на верный адрес и сбрасывают фильтр", async ({ page }) => {
    await otkryt(page);
    await expect(filtr(page).getByRole("link", { name: "все" })).toHaveAttribute("href", "?s=divan");
    await expect(filtr(page).getByRole("link", { name: "непроверенные" })).toHaveAttribute("href", "?s=divan&f=todo");
    await expect(filtr(page).getByRole("link", { name: "брак" })).toHaveAttribute("href", "?s=divan&f=bad");
    // разделы всегда открываются без фильтра — это и есть «сбросить»
    await expect(razdely(page).getByRole("link", { name: /Все товары/ })).toHaveAttribute("href", "?s=all");
    await expect(razdely(page).getByRole("link", { name: /Стулья/ })).toHaveAttribute("href", "?s=stul");
    await filtr(page).getByRole("link", { name: "все" }).click();
    await expect(page).toHaveURL(`${BASE}/?s=divan`);
    // «Сменить» проверяющего — единственная кнопка вне фильтров; имя запомнено
    await expect(page.getByText(`проверяет ${REVIEWER}`)).toBeVisible();
  });

  test("доступность: у ссылок и кнопок есть имя; Tab проходит фильтр с видимой обводкой; текст пустоты читается (не в пустом aria-hidden)", async ({ page }) => {
    await otkryt(page);
    const bezImeni = await page.locator("a, button, textarea, input").evaluateAll((els) => els.filter((e) => !((e.getAttribute("aria-label") ?? "").trim() || (e.textContent ?? "").trim() || e.getAttribute("title"))).map((e) => e.outerHTML.slice(0, 120)));
    expect(bezImeni, "элементы без подписи").toEqual([]);
    const tekst = page.getByText("Брака в этом разделе нет.");
    expect(await tekst.evaluate((e) => !e.closest("[aria-hidden=true]"))).toBe(true);
    const ssylka = filtr(page).getByRole("link", { name: "все" });
    for (let i = 0; i < 40 && !(await ssylka.evaluate((e) => e === document.activeElement)); i++) await page.keyboard.press("Tab");
    await expect(ssylka, "Tab дошёл до «все»").toBeFocused();
    const st = await ssylka.evaluate((e) => { const c = getComputedStyle(e); return { w: parseFloat(c.outlineWidth), s: c.outlineStyle, sh: c.boxShadow }; });
    expect((st.s !== "none" && st.w > 0) || st.sh !== "none", `обводка фокуса: ${JSON.stringify(st)}`).toBe(true);
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(`${BASE}/?s=divan`);
  });

  for (const w of WIDTHS) {
    test(`ширина ${w}: без горизонтальной прокрутки страницы, цели фильтра не меньше 44 px, кадр в отчёт`, async ({ page }, testInfo) => {
      await page.setViewportSize({ width: w, height: 800 });
      await otkryt(page);
      const doc = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
      expect(doc.sw, `страница шире окна: ${JSON.stringify(doc)}`).toBeLessThanOrEqual(doc.cw);
      for (const sel of ["h1", "[role=group][aria-label=Фильтр]"]) {
        const r = await page.locator(sel).first().boundingBox();
        expect(r, sel).not.toBeNull();
        expect(r!.x, `${sel} слева`).toBeGreaterThanOrEqual(0);
        expect(r!.x + r!.width, `${sel} справа`).toBeLessThanOrEqual(w + 0.5);
      }
      const t = (await page.getByText("Брака в этом разделе нет.").boundingBox())!;
      expect(t.x).toBeGreaterThanOrEqual(0);
      expect(t.x + t.width, "текст пустоты не выходит вправо").toBeLessThanOrEqual(w + 0.5);
      for (const name of ["все", "непроверенные", "брак"]) {
        const r = (await filtr(page).getByRole("link", { name }).boundingBox())!;
        expect(r.height, `высота «${name}»`).toBeGreaterThanOrEqual(44);
      }
      const png = await page.screenshot({ fullPage: true });
      await testInfo.attach(`q70-nenajdeno-${w}.png`, { body: png, contentType: "image/png" });
      await page.screenshot({ path: testInfo.outputPath(`q70-nenajdeno-${w}.png`), fullPage: true });
    });
  }
});

test.describe("q70 · nenajdeno: права (настоящий сервер)", () => {
  test("без входа адрес с фильтром (?s=…&f=bad) — та же форма «Код доступа»: ни списка, ни «Брака в этом разделе нет.», ни счётчиков", async ({ page }) => {
    for (const q of ["?f=bad", "?s=divan&f=bad", "?s=net-takogo&f=todo"]) {
      const r = await page.goto(`/lab/mesh-check${q}`);
      expect(r?.status(), `${q}: страница не падает`).toBeLessThan(500);
      await expect(page.getByLabel("Код доступа"), q).toBeVisible();
      await expect(page.getByRole("heading", { level: 1, name: "Проверка мешей" }), q).toHaveCount(0);
      await expect(page.getByText(/Брака в этом разделе|Здесь всё проверено|проверено \d+ из/), q).toHaveCount(0);
      await expect(page.locator("section[data-sku]"), q).toHaveCount(0);
    }
  });

  test("без входа ручка списка с фильтром не отдаёт ни строки", async ({ request }) => {
    const r = await request.get("/api/lab/mesh-audit/items?f=bad&s=divan", { maxRedirects: 0 });
    expect([401, 403, 404], `items: ${r.status()}`).toContain(r.status());
    const t = await r.text();
    expect(t).not.toMatch(/sku|imageUrl|generationKey/);
  });

  test.fixme("проверяющий со входом: фильтр «брак» на базе без брака показывает «Брака в этом разделе нет.»", async () => {
    // Причина: нужны секрет проверяющего (MESH_REVIEW_SECRET) и заполненные `mesh_audit_items` (все «Ок», брака нет); пустая тестовая база без выдуманных товаров даёт не это состояние,
    // а «Диваны» не появятся вовсе. Вид пустого ответа проверен выше на настоящем компоненте; вход и база — отдельная задача директору.
  });
});
