import { createRequire } from "node:module";
import path from "node:path";
import { expect, test, type Locator, type Page } from "@playwright/test";

// q70 «Проверка мешей», состояние `spisok` (список карточек на странице `/lab/mesh-check`; Z3110, план Астры №360, тип В — независимая проверка уже работающего экрана).
// Состав состояния — из `maket-vse/sverka-en-dannye/izvlecheno.json` (ключ q70, spisok): заголовок «Проверка мешей», «Проверено N из M», разделы по типу товара, фильтр
// «Все / Не проверены / Брак», карточки «#N · имя» с «✓ Ок» / «✕ Брак», «Подробнее», «Назад / Вперёд» (на экране — «← назад» и «следующие 20 →»).
// Две части.
//  1) Экран в браузере: настоящий `MeshCheckBoard` с тремя карточками по образцу макета (#1 ждёт проверки, #2 «брак, на переделке», #3 проверен), нажатия «Ок/Брак» уходят в
//     ручку отметок, которую подменяет тест (база, вход и конвейер не нужны). Собирается тут же (esbuild → JS, настоящий Tailwind проекта → CSS), как e2e/lk/m4/fid.spec.ts.
//  2) Права: на настоящем сервере без входа проверяющего страница показывает только форму «Код доступа» (без списка и имён товаров), а ручки отметок и комментариев не принимают
//     нажатие (401/404). Вид списка со входом на тестовой базе получить нельзя без выдуманных данных (нужны секрет проверяющего и заполненные `mesh_audit_*`) — `test.fixme` ниже.
// Расхождения макета и экрана (в отчёте сдачи, не в проверках): макет «Проверено / из 1 236», «Партия 3 из 62», строка «Hoff · 8 990 ₽ · в наличии», «габариты · путь в 3D 5 из 5»,
// «Подробнее ›» — на экране этих полей нет (макет опережает код, «довести до макета» — задача Б).

const need = createRequire(path.join(process.cwd(), "package.json"));
const BASE = "http://mesh.test";
const WIDTHS = [375, 768, 1600, 1920] as const;
const REVIEWER = "Проверяющий Тест";

const ENTRY = `
import { createRoot } from "react-dom/client";
import { MeshCheckBoard } from "@/components/lab/MeshCheckBoard";
import { MeshCheckReviewer } from "@/components/lab/MeshCheckReviewer";
import { countSections } from "@/lib/mesh-audit/sections";
const PIC = "data:image/svg+xml;utf8," + encodeURIComponent("<svg xmlns='http://www.w3.org/2000/svg' width='400' height='400'><rect width='400' height='400' fill='#ddd'/></svg>");
const base = { generationKey: "g1", seed: 7, attempt: 1, generatedAt: "2026-12-30T10:00:00Z", photoStale: false, variantsNote: null, redoneAt: null, seenAt: null, reworkError: null, reworkStatus: null,
  imageUrl: PIC, posterUrl: PIC, posterHdUrl: PIC, modelPath: "m.glb", markBy: null, markWasBad: false, note: null, noteSeq: null };
const items = [
  { ...base, id: 4, sku: "STUL-0004", role: "стул", name: "Стул Виндзор, дуб", status: "ready", manualAttempts: 0, mark: null, reviewState: "ozhidaet" },
  { ...base, id: 5, sku: "DIVAN-0005", role: "диван", name: "Диван-кровать Мелоди серый", status: "redo_queued", manualAttempts: 2, mark: "bad", markBy: "Анна", reviewState: "brak" },
  { ...base, id: 6, sku: "DIVAN-0006", role: "диван", name: "Диван угловой Нордик левый", status: "ready", manualAttempts: 0, mark: "ok", markBy: "Анна", reviewState: "proveren" },
];
const counts = countSections(items.map((i) => ({ role: i.role, checked: i.mark === "ok" || i.mark === "bad" })));
createRoot(document.getElementById("root")).render(
  <div className="bg-secondary">
    <MeshCheckReviewer>
      <MeshCheckBoard items={items} counts={counts} section="all" filter="all" page={Number(new URLSearchParams(location.search).get("p")) || 1} pages={3} modelUrls={{}} firstRank={1} seen={3} seenTotal={60} />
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
      stdin: { contents: ENTRY, loader: "tsx", resolveDir: cwd, sourcefile: "q70-spisok-entry.tsx" },
      bundle: true, write: false, format: "iife", platform: "browser", jsx: "automatic", minify: true, logLevel: "silent",
      define: { "process.env.NODE_ENV": '"production"', "process.env": "{}" }, alias: { "@": cwd },
    });
    const twPath = need.resolve("@tailwindcss/postcss");
    const postcss = createRequire(twPath)("postcss") as (plugins: unknown[]) => { process(css: string, o: { from: string }): Promise<{ css: string }> };
    const tw = need("@tailwindcss/postcss") as () => unknown;
    const out = await postcss([tw()]).process(CSS_IN, { from: path.join(cwd, "e2e", "q70-spisok.css") });
    return { js: built.outputFiles[0]!.text, css: out.css };
  })();
  return bundle;
}

type Press = { itemId: number; press: string; reviewer: string; expected: string | null };
async function otkryt(page: Page, presses: Press[] = []) {
  const b = await sobrat();
  await page.addInitScript((name) => localStorage.setItem("mesh-check-reviewer", name), REVIEWER);
  await page.route(`${BASE}/**`, async (route) => {
    const u = new URL(route.request().url());
    if (u.pathname === "/b.js") return route.fulfill({ contentType: "text/javascript", body: b.js });
    if (u.pathname === "/b.css") return route.fulfill({ contentType: "text/css", body: b.css });
    if (u.pathname === "/api/lab/mesh-audit/marks") {
      // ручка отметок подменена: повтор той же кнопки снимает отметку, другая — ставит свою (как на сервере)
      const body = route.request().postDataJSON() as Press;
      presses.push(body);
      const cur = body.expected;
      const mark = cur === body.press ? null : body.press;
      const item = { id: body.itemId, generationKey: "g1", mark, status: "ready", manualAttempts: 0, reviewState: mark === "ok" ? "proveren" : mark === "bad" ? "brak" : "ozhidaet" };
      return route.fulfill({ contentType: "application/json", body: JSON.stringify({ item: await itemFull(page, item) }) });
    }
    if (u.pathname === "/api/lab/mesh-audit/notes") return route.fulfill({ status: 200, contentType: "application/json", body: "{}" });
    if (u.pathname === "/") {
      return route.fulfill({ contentType: "text/html", body: `<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><link rel="stylesheet" href="/b.css"></head><body><div id="root"></div><script src="/b.js"></script></body></html>` });
    }
    return route.fulfill({ contentType: "text/html", body: `<!doctype html><html><body><h1 id="stub">stub</h1></body></html>` });   // переходы по ссылкам: проверяем адрес
  });
  await page.goto(`${BASE}/`);
  await page.getByRole("heading", { level: 1, name: "Проверка мешей" }).waitFor();
}
// полная карточка для ответа ручки: берём поля из страницы (имя, sku, фото) и накладываем новое состояние
async function itemFull(page: Page, patch: { id: number } & Record<string, unknown>) {
  const card = await page.locator(`#c${patch.id}`).evaluate((e) => ({ sku: e.getAttribute("data-sku"), name: e.querySelector("h2")?.textContent?.replace(/^#\d+ · /, "") ?? null }));
  const role = patch.id === 4 ? "стул" : "диван";
  return { generatedAt: "2026-12-30T10:00:00Z", seed: 7, attempt: 1, photoStale: false, variantsNote: null, redoneAt: null, seenAt: null, reworkError: null, reworkStatus: null, imageUrl: null, posterUrl: null, posterHdUrl: null,
    modelPath: "m.glb", markBy: REVIEWER, markWasBad: false, note: null, noteSeq: null, role, ...card, ...patch };
}

const karta = (page: Page, n: number) => page.locator("section[data-sku]").nth(n - 1);
// цель для пальца не меньше 44×44: все ссылки/кнопки из списка (их ровно `skolkoVsego`, чтобы пропавшая ссылка не «проходила» проверку)
async function malenkie(page: Page, gruppy: Locator[], skolkoVsego: number) {
  const razmery: { imya: string; w: number; h: number }[] = [];
  for (const g of gruppy) for (const el of await g.all()) {
    const r = (await el.boundingBox())!;
    razmery.push({ imya: ((await el.textContent()) ?? "").replace(/\s+/g, " ").trim(), w: Math.round(r.width), h: Math.round(r.height) });
  }
  expect(razmery.length, `целей: ${JSON.stringify(razmery)}`).toBe(skolkoVsego);
  expect(razmery.filter((x) => x.w < 44 || x.h < 44), "меньше 44 px").toEqual([]);
}
const skolko = (page: Page) => page.getByText(/проверено \d+ из \d+ · \d+ %/).first();

test.describe("q70 · spisok: список карточек", () => {
  test("состав: заголовок, итог, разделы, фильтр, три карточки, листание — как в состоянии spisok макета", async ({ page }) => {
    await otkryt(page);
    await expect(skolko(page)).toHaveText(/проверено 2 из 3 · 67 %/);
    const razdely = page.getByRole("navigation", { name: "Разделы" });
    await expect(razdely.getByRole("link", { name: /Все товары/ })).toHaveAttribute("aria-current", "page");
    await expect(razdely.getByRole("link", { name: /Диваны/ })).toContainText("2/2");
    await expect(razdely.getByRole("link", { name: /Стулья/ })).toContainText("0/1");
    const filtr = page.getByRole("group", { name: "Фильтр" });
    for (const t of ["все", "непроверенные", "брак"]) await expect(filtr.getByRole("link", { name: t }), t).toBeVisible();
    await expect(filtr.getByRole("link", { name: "все" })).toHaveAttribute("aria-current", "true");
    await expect(page.locator("section[data-sku]")).toHaveCount(3);
    await expect(karta(page, 1).getByRole("heading", { level: 2 })).toHaveText("#1 · Стул Виндзор, дуб");
    await expect(karta(page, 2).getByRole("heading", { level: 2 })).toHaveText("#2 · Диван-кровать Мелоди серый");
    await expect(karta(page, 3).getByRole("heading", { level: 2 })).toHaveText("#3 · Диван угловой Нордик левый");
    for (let n = 1; n <= 3; n++) {
      await expect(karta(page, n).getByRole("button", { name: "✓ Ок" })).toBeVisible();
      await expect(karta(page, n).getByRole("button", { name: "✕ Брак" })).toBeVisible();
    }
    // состояния карточек: ждёт / брак на переделке (2 из 2) / проверен (нажата «Ок»)
    await expect(karta(page, 1).getByRole("button", { name: "✓ Ок" })).toHaveAttribute("aria-pressed", "false");
    await expect(karta(page, 2).getByRole("button", { name: "✕ Брак" })).toHaveAttribute("aria-pressed", "true");
    await expect(karta(page, 2)).toContainText("на переделке 2 из 2");
    await expect(karta(page, 3).getByRole("button", { name: "✓ Ок" })).toHaveAttribute("aria-pressed", "true");
    // модели нет в залитой партии — честная метка, а не пустое окно
    await expect(karta(page, 1).getByText("3D — в другой партии")).toBeVisible();
    // листание: 1 из 3, «следующие 20 →» ведёт на страницу 2 того же раздела
    await expect(page.getByRole("navigation", { name: "Страницы" })).toContainText("1 из 3");
    await expect(page.getByRole("link", { name: /следующие 20/ })).toHaveAttribute("href", "?s=all&p=2");
    await expect(page.getByRole("link", { name: /назад/ })).toHaveCount(0);   // на первой странице «назад» нет
  });

  test("действия: «Ок» ставит отметку и двигает итог, повтор снимает; «Брак» — отдельная отметка; переходы по разделу и фильтру — ссылками", async ({ page }) => {
    const presses: Press[] = [];
    await otkryt(page, presses);
    const ok1 = karta(page, 1).getByRole("button", { name: "✓ Ок" });
    await ok1.click();
    await expect(ok1).toHaveAttribute("aria-pressed", "true");
    await expect(skolko(page)).toHaveText(/проверено 3 из 3 · 100 %/);
    expect(presses[0]).toMatchObject({ itemId: 4, press: "ok", reviewer: REVIEWER, expected: null });
    await ok1.click();   // повтор снимает отметку
    await expect(ok1).toHaveAttribute("aria-pressed", "false");
    await expect(skolko(page)).toHaveText(/проверено 2 из 3 · 67 %/);
    expect(presses[1]).toMatchObject({ itemId: 4, press: "ok", expected: "ok" });
    const bad1 = karta(page, 1).getByRole("button", { name: "✕ Брак" });
    await bad1.click();
    await expect(bad1).toHaveAttribute("aria-pressed", "true");
    await expect(karta(page, 1).getByRole("button", { name: "✓ Ок" })).toHaveAttribute("aria-pressed", "false");
    expect(presses[2]).toMatchObject({ itemId: 4, press: "bad" });
    // разделы и фильтр — обычные ссылки с адресом ?s=&f=
    await expect(page.getByRole("navigation", { name: "Разделы" }).getByRole("link", { name: /Стулья/ })).toHaveAttribute("href", "?s=stul");
    await expect(page.getByRole("group", { name: "Фильтр" }).getByRole("link", { name: "непроверенные" })).toHaveAttribute("href", "?s=all&f=todo");
    await expect(page.getByRole("group", { name: "Фильтр" }).getByRole("link", { name: "брак" })).toHaveAttribute("href", "?s=all&f=bad");
    // увеличение фото: окно с названием товара, Esc закрывает, фокус возвращается не в пустоту
    await karta(page, 2).getByRole("button", { name: "Увеличить фото товара" }).click();
    const okno = page.getByRole("dialog", { name: "Диван-кровать Мелоди серый" });
    await expect(okno).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(okno).toHaveCount(0);
  });

  test("доступность: у всех кнопок и ссылок есть имя; «Ок/Брак» — переключатели с состоянием; Tab доходит до кнопок с видимой обводкой; комментарий подписан", async ({ page }) => {
    await otkryt(page);
    const bezImeni = await page.locator("a, button, textarea, input").evaluateAll((els) => els.filter((e) => !((e.getAttribute("aria-label") ?? "").trim() || (e.textContent ?? "").trim() || e.getAttribute("title"))).map((e) => e.outerHTML.slice(0, 120)));
    expect(bezImeni, "элементы без подписи").toEqual([]);
    await expect(page.getByRole("group", { name: "Оценка модели" })).toHaveCount(3);
    await expect(page.getByRole("textbox", { name: /Комментарий к модели/ })).toHaveCount(3);
    const knopka = karta(page, 1).getByRole("button", { name: "✓ Ок" });
    for (let i = 0; i < 60 && !(await knopka.evaluate((e) => e === document.activeElement)); i++) await page.keyboard.press("Tab");
    await expect(knopka, "Tab дошёл до «Ок» первой карточки").toBeFocused();
    const st = await knopka.evaluate((e) => { const c = getComputedStyle(e); return { w: parseFloat(c.outlineWidth), s: c.outlineStyle, sh: c.boxShadow }; });
    expect((st.s !== "none" && st.w > 0) || st.sh !== "none", `обводка фокуса у «Ок»: ${JSON.stringify(st)}`).toBe(true);
    await page.keyboard.press("Enter");   // с клавиатуры тоже ставится отметка
    await expect(knopka).toHaveAttribute("aria-pressed", "true");
  });

  for (const w of WIDTHS) {
    test(`ширина ${w}: без горизонтальной прокрутки страницы, кнопки не меньше 44 px, кадр в отчёт`, async ({ page }, testInfo) => {
      await page.setViewportSize({ width: w, height: 900 });
      await otkryt(page);
      const doc = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
      expect(doc.sw, `страница шире окна: ${JSON.stringify(doc)}`).toBeLessThanOrEqual(doc.cw);
      // разделы на телефоне листаются вбок внутри своей полосы — это нормально; сама страница — нет
      for (const sel of ["h1", "[data-testid=mesh-check-list]", "nav[aria-label=Страницы]"]) {
        const r = await page.locator(sel).first().boundingBox();
        expect(r, sel).not.toBeNull();
        expect(r!.x, `${sel} слева`).toBeGreaterThanOrEqual(0);
        expect(r!.x + r!.width, `${sel} справа`).toBeLessThanOrEqual(w + 0.5);
      }
      for (const name of ["✓ Ок", "✕ Брак"]) {
        const r = (await karta(page, 1).getByRole("button", { name }).boundingBox())!;
        expect(r.height, `высота «${name}»`).toBeGreaterThanOrEqual(44);
        expect(r.width, `ширина «${name}» не меньше 44`).toBeGreaterThanOrEqual(44);
      }
      // и всё, что нажимают пальцем в шапке и внизу: вкладки разделов, фильтр, «следующие 20 →» (Z3892: раньше мерились только «Ок/Брак»)
      await expect(page.getByRole("navigation", { name: "Разделы" }).getByRole("link")).toHaveCount(3);   // «Все товары», «Диваны», «Стулья»
      await malenkie(page, [
        page.getByRole("navigation", { name: "Разделы" }).getByRole("link"),
        page.getByRole("group", { name: "Фильтр" }).getByRole("link"),
        page.getByRole("navigation", { name: "Страницы" }).getByRole("link"),
      ], 7);   // 3 раздела + 3 фильтра + «следующие 20 →»
      // половины карточки (фото и окно меша): на телефоне друг под другом, на ПК рядом и одной высоты
      const [f, m] = await Promise.all([karta(page, 1).locator("[data-half=photo]").boundingBox(), karta(page, 1).locator("[data-half=model]").boundingBox()]);
      if (w >= 640) { expect(Math.abs(f!.y - m!.y), "рядом").toBeLessThan(2); expect(m!.width, "окно меша шире фото").toBeGreaterThan(f!.width); }
      else expect(m!.y, "на телефоне под фото").toBeGreaterThan(f!.y + f!.height - 2);
      const png = await page.screenshot({ fullPage: true });
      await testInfo.attach(`q70-spisok-${w}.png`, { body: png, contentType: "image/png" });
      await page.screenshot({ path: testInfo.outputPath(`q70-spisok-${w}.png`), fullPage: true });
      // страница 2 из 3: «← назад» и «следующие 20 →» — тоже не меньше 44 px
      await page.goto(`${BASE}/?p=2`);
      await expect(page.getByRole("navigation", { name: "Страницы" })).toContainText("2 из 3");
      await malenkie(page, [page.getByRole("navigation", { name: "Страницы" }).getByRole("link")], 2);
    });
  }
});

test.describe("q70 · spisok: права (настоящий сервер)", () => {
  test("без входа проверяющего страница — только форма «Код доступа», ни списка, ни названий товаров", async ({ page }) => {
    const r = await page.goto("/lab/mesh-check");
    expect(r?.status(), "страница отвечает, не падает").toBeLessThan(500);
    await expect(page.getByLabel("Код доступа")).toBeVisible();
    await expect(page.getByRole("heading", { level: 1, name: "Проверка мешей" })).toHaveCount(0);
    await expect(page.locator("section[data-sku]")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "✓ Ок" })).toHaveCount(0);
  });

  test("без входа ручки отметок и комментариев не принимают нажатие", async ({ request }) => {
    const mark = await request.post("/api/lab/mesh-audit/marks", { data: { itemId: 1, generationKey: "g", press: "ok", expected: null, reviewer: "Тест", idemKey: "x-1" }, maxRedirects: 0 });
    expect([401, 403, 404], `marks: ${mark.status()}`).toContain(mark.status());
    const note = await request.post("/api/lab/mesh-audit/notes", { data: { itemId: 1, generationKey: "g", note: "x" }, maxRedirects: 0 });
    expect([401, 403, 404], `notes: ${note.status()}`).toContain(note.status());
    const list = await request.get("/api/lab/mesh-audit/items", { maxRedirects: 0 });
    expect([401, 403, 404], `items: ${list.status()}`).toContain(list.status());
  });

  test.fixme("проверяющий со входом видит список из базы: итог, разделы, карточки и «Ок/Брак» пишутся в журнал", async () => {
    // Причина: на пустой тестовой базе нет ни секрета проверяющего (MESH_REVIEW_SECRET), ни строк `mesh_audit_items` — состояние spisok получилось бы только на выдуманных товарах,
    // а задача это запрещает. Экран с карточками по макету проверен выше (часть 1); нужны настоящий вход и партия из конвейера — отдельная задача директору.
  });
});
