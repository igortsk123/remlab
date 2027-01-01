import { expect, test, type Page, type TestInfo } from "@playwright/test";

// Z3276 (план Астры №189, тип В, M9b «Подключение сайта», состояние lk-oshibka = «Список не загрузился»). Независимая e2e-проверка: код экрана не менялся.
// Состояния и подписи макета — maket-vse/sverka-en-dannye/izvlecheno.json, ключ m9b, lk-oshibka; экран — `/lk/klyuchi` (`components/lk/KeysView.tsx`).
//
// ЧТО РАБОТАЕТ БЕЗ БАЗЫ (идёт всегда): права — кто НЕ видит экран и его ручки. Без входа страница уводит на `/lk/vhod`, ручки отвечают 401 (чужой источник — 403),
// подделанная cookie `lk_partner` не пускает (только при TRIAL_OWN_KEY; сверку подписи этот тест не доказывает — см. ниже); страница, куда уводит, на 4 ширинах не едет вбок (кадры — в отчёт).
// ЧТО В test.fixme (с причиной): само состояние ошибки. Страница `/lk/klyuchi` проверяет вход по базе (`partner_staff` ⨝ `partners`, lib/lk/auth.ts:activeStaff):
// без строки настоящего партнёра сервер не отдаёт экран вообще, а заводить партнёра «для теста» — выдуманные данные, которые задача запрещает.
// Тела написаны полностью и запускаются сами, когда дана cookie настоящего партнёра тестового стенда: E2E_LK_COOKIE=<значение lk_partner> (у администратора компании).
// ❗ Эти тела НЕ прогонялись (на cpu1 нет такого партнёра) — проверены только чтением кода `KeysView.tsx`.
//
// Подделанная cookie: тест проверяет только итог «с фальшивкой экран и ручки закрыты». Саму проверку подписи он НЕ ловит: в пустой базе у подделки нет сотрудника,
// и сервер отказывает и без сверки подписи (поломка «подпись не проверяется» здесь остаётся зелёной — замер r30, Z3276-priemka2). Подпись проверяет юнит-тест
// без базы: tests/unit/lk-partner-session.test.ts, «подмена сотрудника, срока или подписи…» (verifyLkToken с чужой подписью → null).
// Без ключа подписи (`TRIAL_OWN_KEY`, ≥32 знаков) сервер отвергает ЛЮБУЮ cookie сам — поэтому без него тест явно пропускается (пропуск ≠ зелёный).
// Серверу и тесту нужен один и тот же ключ (выдуманный, только для прогона; в CI сервер playwright.config.ts стартует без него — там тест пропущен):
//   TRIAL_OWN_KEY=<≥32 знаков> pnpm exec playwright test e2e/lk/m9b/lk-oshibka.spec.ts   (сервер запускать с тем же TRIAL_OWN_KEY; как в e2e/trial-env.ts)

const SHIRINY = [375, 768, 1600, 1920] as const;
const LK_COOKIE = (process.env.E2E_LK_COOKIE ?? "").trim();
const PRICHINA = "страница /lk/klyuchi отдаётся только вошедшему партнёру: вход проверяется по базе (partner_staff + partners), а партнёра «для теста» заводить нельзя — это выдуманные данные; тело запускается с E2E_LK_COOKIE";

/** Подпись-«пустышка» нужной формы: `<id>.<срок, мс>.<64 hex>` — форма верная, подпись чужая. */
const podelka = () => `7.${Date.now() + 3_600_000}.${"0".repeat(64)}`;

/** Слова, которые видит только вошедший администратор компании. */
const TOLKO_DLYA_VOSHEDSHEGO = ["Создать ключ", "Ключи для сайта", "Сообщения о готовности", "Адрес для сообщений", "Пароль для сообщений", "Отозвать"];

async function kadr(page: Page, testInfo: TestInfo, imya: string): Promise<void> {
  const p = testInfo.outputPath(`${imya}.png`);
  await page.screenshot({ path: p, fullPage: false });
  await testInfo.attach(imya, { path: p, contentType: "image/png" });
}
const vbok = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

// ───────────────────────── права: без входа экран и ручки закрыты ─────────────────────────

test.describe("Z3276 · M9b lk-oshibka · права (без входа)", () => {
  test("/lk/klyuchi без входа уводит на /lk/vhod и не показывает ничего из «Подключения сайта»", async ({ page }) => {
    const r = await page.goto("/lk/klyuchi", { waitUntil: "networkidle" });
    expect(r?.status()).toBe(200);
    expect(new URL(page.url()).pathname).toBe("/lk/vhod");
    await expect(page.getByLabel("Телефон")).toBeVisible();
    const tekst = await page.locator("body").innerText();
    for (const slovo of [...TOLKO_DLYA_VOSHEDSHEGO, "Подключение сайта", "Не получилось загрузить", "Повторить"]) expect(tekst, `«${slovo}» виден без входа`).not.toContain(slovo);
  });

  test("подделанная cookie lk_partner (чужая подпись) экран не открывает: та же страница входа", async ({ browser, baseURL }) => {
    test.skip(!(process.env.TRIAL_OWN_KEY ?? "").trim(), "нет TRIAL_OWN_KEY: сервер без ключа отвергает любую cookie сам — тест был бы пуст (см. шапку файла); пропуск ≠ зелёный");
    const ctx = await browser.newContext({ baseURL, storageState: { cookies: [{ name: "lk_partner", value: podelka(), domain: new URL(baseURL!).hostname, path: "/", httpOnly: true, secure: false, sameSite: "Lax", expires: -1 }], origins: [] } });
    const page = await ctx.newPage();
    await page.goto("/lk/klyuchi", { waitUntil: "networkidle" });
    expect(new URL(page.url()).pathname).toBe("/lk/vhod");
    expect(await page.locator("body").innerText()).not.toContain("Подключение сайта");
    const a = await ctx.request.get("/api/lk/keys");
    expect(a.status()).toBe(401);
    await ctx.close();
  });

  test("ручка списка ключей /api/lk/keys без входа — 401 без данных (от неё зависит состояние «ошибка»)", async ({ request }) => {
    const r = await request.get("/api/lk/keys");
    expect(r.status()).toBe(401);
    expect(r.headers()["cache-control"]).toContain("no-store");
    expect(await r.json()).toEqual({ error: "unauthorized" });
  });

  test("ручки изменения без входа — 401, с чужого источника — 403; данных не выдают", async ({ request, baseURL }) => {
    const svoj = { origin: baseURL!, "content-type": "application/json" };
    const chuzhoj = { origin: "https://evil.example", "content-type": "application/json" };
    const vizovy: Array<[string, string, string, unknown]> = [
      ["POST", "/api/lk/keys", "новый ключ", { label: "тест" }],
      ["DELETE", "/api/lk/keys/00000000-0000-4000-8000-000000000000", "отзыв ключа", undefined],
      ["PUT", "/api/lk/webhook", "адрес сообщений", { url: "https://example.com/hook" }],
      ["POST", "/api/lk/webhook", "смена пароля сообщений", { revokeOld: false }],
    ];
    for (const [metod, put, imya, telo] of vizovy) {
      const a = await request.fetch(put, { method: metod, headers: svoj, data: telo });
      expect(a.status(), `${imya}: без входа`).toBe(401);
      const b = await request.fetch(put, { method: metod, headers: chuzhoj, data: telo });
      expect(b.status(), `${imya}: чужой источник`).toBe(403);
      expect(await b.text(), `${imya}: в ответе чужому нет ключей`).not.toMatch(/"key"|"secret"|"keys"/);
    }
  });

  for (const w of SHIRINY) {
    test(`ширина ${w}: куда уводит без входа — нет горизонтальной прокрутки, форма целиком в окне; кадр в отчёт`, async ({ page }, testInfo) => {
      await page.setViewportSize({ width: w, height: w < 800 ? 812 : 900 });
      await page.goto("/lk/klyuchi", { waitUntil: "networkidle" });
      expect(new URL(page.url()).pathname).toBe("/lk/vhod");
      expect(await vbok(page), `горизонтальная прокрутка на ${w}`).toBeLessThanOrEqual(0);
      const f = await page.locator("form").first().boundingBox();
      expect(f).not.toBeNull();
      expect(f!.x).toBeGreaterThanOrEqual(0);
      expect(f!.x + f!.width).toBeLessThanOrEqual(w);
      await kadr(page, testInfo, `lk-klyuchi-bez-vhoda-${w}`);
    });
  }
});

// ───────────────────────── состояние lk-oshibka (вошедший партнёр) ─────────────────────────

test.describe("Z3276 · M9b lk-oshibka · вошедший администратор компании", () => {
  const ZAGOLOVOK = "Не получилось загрузить";
  const POYASNENIE = "Проверьте соединение и попробуйте ещё раз.";
  const oshibka = (page: Page) => page.locator('[role="alert"]', { hasText: ZAGOLOVOK });

  /** Войти cookie партнёра и подменить ответ списка ключей на сбой сервера (база и данные партнёра не меняются). Возвращает счётчик запросов списка. */
  async function sOshibkoj(page: Page, baseURL: string, status = 500): Promise<{ n: number }> {
    await page.context().addCookies([{ name: "lk_partner", value: LK_COOKIE, url: baseURL }]);
    const c = { n: 0 };
    await page.route("**/api/lk/keys", async (route) => {
      if (route.request().method() !== "GET") return route.continue();
      c.n += 1;
      await route.fulfill({ status, contentType: "application/json", body: JSON.stringify({ error: "boom" }) });
    });
    return c;
  }

  test("состояние: сбой списка — заголовок «Подключение сайта» остаётся, под ним «Не получилось загрузить», пояснение и «Повторить»; ключей и форм нет", async ({ page, baseURL }) => {
    test.fixme(!LK_COOKIE, PRICHINA);
    await sOshibkoj(page, baseURL!);
    await page.goto("/lk/klyuchi");
    await expect(page.getByRole("heading", { level: 1, name: "Подключение сайта" })).toBeVisible();
    await expect(oshibka(page)).toBeVisible();
    await expect(oshibka(page)).toContainText(POYASNENIE);
    await expect(oshibka(page).getByRole("button", { name: "Повторить" })).toBeVisible();
    const tekst = await page.locator("body").innerText();
    for (const slovo of TOLKO_DLYA_VOSHEDSHEGO) expect(tekst, `«${slovo}» при ошибке списка`).not.toContain(slovo);
    await expect(page.getByText("Загружаем…")).toHaveCount(0);
  });

  test("действие: «Повторить» снова спрашивает список; пока сбой держится — ошибка остаётся, страница не падает", async ({ page, baseURL }) => {
    test.fixme(!LK_COOKIE, PRICHINA);
    const c = await sOshibkoj(page, baseURL!);
    await page.goto("/lk/klyuchi");
    await expect(oshibka(page)).toBeVisible();
    const pered = c.n;
    await oshibka(page).getByRole("button", { name: "Повторить" }).click();
    await expect.poll(() => c.n).toBeGreaterThan(pered);
    await expect(oshibka(page)).toBeVisible();
    expect(new URL(page.url()).pathname).toBe("/lk/klyuchi");
  });

  test("действие: ответ 401 (вход кончился) — экран уводит на /lk/vhod, а не показывает «ошибку»", async ({ page, baseURL }) => {
    test.fixme(!LK_COOKIE, PRICHINA);
    await sOshibkoj(page, baseURL!, 401);
    await page.goto("/lk/klyuchi");
    await page.waitForURL("**/lk/vhod");
  });

  for (const w of SHIRINY) {
    test(`ширина ${w}: ошибка целиком в окне, без горизонтальной прокрутки; кадр в отчёт`, async ({ page, baseURL }, testInfo) => {
      test.fixme(!LK_COOKIE, PRICHINA);
      await page.setViewportSize({ width: w, height: w < 800 ? 812 : 900 });
      await sOshibkoj(page, baseURL!);
      await page.goto("/lk/klyuchi");
      await expect(oshibka(page)).toBeVisible();
      expect(await vbok(page)).toBeLessThanOrEqual(0);
      const b = await oshibka(page).boundingBox();
      expect(b!.x).toBeGreaterThanOrEqual(0);
      expect(b!.x + b!.width).toBeLessThanOrEqual(w);
      const k = await oshibka(page).getByRole("button", { name: "Повторить" }).boundingBox();
      expect(k!.x + k!.width).toBeLessThanOrEqual(w);
      await kadr(page, testInfo, `lk-klyuchi-oshibka-${w}`);
    });
  }

  test("доступность: ошибка объявляется (role=alert), у кнопки есть название, Tab доходит до «Повторить», Enter повторяет запрос", async ({ page, baseURL }) => {
    test.fixme(!LK_COOKIE, PRICHINA);
    const c = await sOshibkoj(page, baseURL!);
    await page.goto("/lk/klyuchi");
    await expect(oshibka(page)).toBeVisible();
    const knopka = oshibka(page).getByRole("button", { name: "Повторить" });
    for (let i = 0; i < 12 && !(await knopka.evaluate((e) => e === document.activeElement)); i++) await page.keyboard.press("Tab");
    await expect(knopka).toBeFocused();
    const pered = c.n;
    await page.keyboard.press("Enter");
    await expect.poll(() => c.n).toBeGreaterThan(pered);
  });

  test.fixme("подписи макета: «Список не загрузился.» / «Окно на сайтах работает как раньше.» / кнопка «Обновить» — в работающем экране другие: «Не получилось загрузить» / «Проверьте соединение и попробуйте ещё раз.» / «Повторить» (расхождение макета и кода; решать владельцу/дизайнеру)", async ({ page }) => {
    await page.goto("/lk/klyuchi");
    await expect(page.getByText("Список не загрузился.")).toBeVisible();
    await expect(page.getByText("Окно на сайтах работает как раньше.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Обновить" })).toBeVisible();
  });
});
