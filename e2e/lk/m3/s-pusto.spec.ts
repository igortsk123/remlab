// Z3324 (план Астры №516, тип В): независимая e2e-проверка состояния «s-pusto» экрана M3 «Ссылки покупателей» (Админ, `/admin/ssylki-pokupatelej`) — «визитов пока нет».
// В коде это режим «пусто впервые» (`modeOf` → `first-empty`, `components/usage/SsylkiView.tsx`): нет ни ссылок, ни визитов, фильтры по умолчанию.
// Код экрана не менялся. Состояние получается на ПУСТОЙ тестовой базе, ничего не выдумывается: данные отчёта сами пусты, пока сбор ничего не записал.
//
// Как запускать (только Azure cpu1, свой порт, пустая тестовая база — рабочую не трогать):
//   сервер — собранное приложение (`pnpm build` в копии) с переменными: TRIAL_OWN_KEY (≥ 32 знаков, любая случайная строка), ADMIN_PHONES=<тестовый телефон>,
//   ADMIN_CODES=<тот же телефон>:<6 цифр>, DATABASE_URL — пустая база с `db/init/*.sql`; сам тест берёт пару из LK_E2E_ADMIN_PAIR="<телефон>:<6 цифр>".
//   `E2E_PORT=<свой порт> LK_E2E_ADMIN_PAIR=… pnpm exec playwright test e2e/lk/m3/s-pusto.spec.ts`
// Не задана пара — файл ПРОПУСКАЕТСЯ (test.skip с причиной, как j-spisok и остальные e2e/lk на своей базе): общий CI (e2e/** по долям) не даёт ни своей базы, ни пары входа, красным он становиться не должен.
// Пропуск не считается зелёным (review-checklist п. 8): приёмщик гоняет файл на cpu1 с парой и смотрит «passed», а не «skipped».

import { expect, test, type BrowserContext, type Page, type TestInfo } from "@playwright/test";

const WIDTHS = [
  { w: 375, h: 667 },
  { w: 768, h: 1024 },
  { w: 1600, h: 900 },
  { w: 1920, h: 1080 },
] as const;

/** Слова настоящего экрана (`components/usage/SsylkiView.tsx`). */
const PATH = "/admin/ssylki-pokupatelej";
const HEADING = "Ссылки покупателей";
const EMPTY_TITLE = "Здесь появятся визиты покупателей";
const EMPTY_TEXT = "Пока пусто: сбор включается кнопкой владельца, и данные идут только с этого момента — задним числом не посчитать. Ссылки туров уже есть в «Все загрузки».";
const TO_UPLOADS = "Открыть «Все загрузки»";

function adminPair(): { phone: string; code: string } {
  const pair = process.env.LK_E2E_ADMIN_PAIR ?? "";
  const i = pair.lastIndexOf(":");
  const phone = pair.slice(0, i);
  const code = pair.slice(i + 1);
  if (i < 1 || !/^\d{6}$/.test(code)) {
    throw new Error("s-pusto: не задан LK_E2E_ADMIN_PAIR=<тестовый телефон>:<6 цифр> — тестовый сервер Админа поднимают по шапке файла (ADMIN_PHONES, ADMIN_CODES, TRIAL_OWN_KEY, пустая база)");
  }
  return { phone, code };
}

async function loginAdmin(context: BrowserContext, base: string): Promise<void> {
  const { phone, code } = adminPair();
  const r = await context.request.post(`${base}/admin/enter`, {
    headers: { "content-type": "application/json", origin: base },
    data: { action: "verify", phone, code, kind: "perm" },
  });
  expect(r.status(), "вход в Админ тестовой парой").toBe(200);
  expect((await context.cookies()).some((c) => c.name === "lk_admin"), "после входа есть cookie lk_admin").toBe(true);
}

/** Заголовок Cookie с настоящей cookie входа. На боевой сборке она `Secure`, а тестовый сервер — http://127.0.0.1: запросник Playwright такую cookie сам не шлёт, поэтому шлём явно. */
async function adminCookie(context: BrowserContext): Promise<{ cookie: string }> {
  const c = (await context.cookies()).find((x) => x.name === "lk_admin");
  expect(c, "есть cookie lk_admin").toBeTruthy();
  return { cookie: `lk_admin=${c!.value}` };
}

/** Фильтр экрана по его `aria-label` (у NativeSelect имя задано так; подпись через getByLabel у него не находится — см. замечание директору). */
const filtr = (page: Page, name: string) => page.locator(`select[aria-label="${name}"]`);

async function openEmpty(page: Page, w: number, h: number): Promise<void> {
  await page.setViewportSize({ width: w, height: h });
  const r = await page.goto(PATH, { waitUntil: "networkidle" });
  expect(r?.status(), "страница открылась").toBe(200);
  await expect(page.getByRole("heading", { name: EMPTY_TITLE })).toBeVisible();
}

const snap = async (page: Page, testInfo: TestInfo, w: number) => {
  const path = testInfo.outputPath(`s-pusto-${w}.png`);
  await page.screenshot({ path, fullPage: true });
  await testInfo.attach(`s-pusto-${w}`, { path, contentType: "image/png" });
};

test.skip(!process.env.LK_E2E_ADMIN_PAIR, "нет LK_E2E_ADMIN_PAIR=<телефон>:<6 цифр>: нужен свой сервер Админа на пустой тестовой базе (см. шапку файла); пропуск ≠ зелёный");

test.describe("M3 «Ссылки покупателей» · s-pusto (визитов пока нет)", () => {
  test("права: без входа и с чужой cookie экрана и отчёта нет (404), неверный код не пускает, верный — пускает", async ({ browser, baseURL }) => {
    const base = baseURL!;
    const anon = await browser.newContext({ baseURL: base, storageState: { cookies: [], origins: [] } });
    expect((await anon.request.get(`${base}${PATH}`)).status(), "страница без входа").toBe(404);
    expect((await anon.request.get(`${base}/api/usage/admin`)).status(), "отчёт без входа").toBe(404);
    await anon.addCookies([{ name: "lk_admin", value: "9999999999999.podelka.00", url: base }]);
    expect((await anon.request.get(`${base}${PATH}`)).status(), "страница с чужой cookie").toBe(404);
    expect((await anon.request.get(`${base}/api/usage/admin`)).status(), "отчёт с чужой cookie").toBe(404);
    const { phone } = adminPair();
    const bad = await anon.request.post(`${base}/admin/enter`, {
      headers: { "content-type": "application/json", origin: base },
      data: { action: "verify", phone, code: "000000", kind: "perm" },
    });
    expect([401, 429], "неверный код").toContain(bad.status());
    await anon.close();

    const ok = await browser.newContext({ baseURL: base, storageState: { cookies: [], origins: [] } });
    await loginAdmin(ok, base);
    expect((await ok.request.get(`${base}${PATH}`, { headers: await adminCookie(ok) })).status(), "страница после входа").toBe(200);
    expect((await ok.request.get(`${base}/api/usage/admin`, { headers: await adminCookie(ok) })).status(), "отчёт после входа").toBe(200);
    await ok.close();
  });

  test("данные: на пустой базе в отчёте нет ни строк таблицы, ни ссылок", async ({ context, baseURL }) => {
    await loginAdmin(context, baseURL!);
    const r = await context.request.get(`${baseURL}/api/usage/admin`, { headers: await adminCookie(context) });
    expect(r.status()).toBe(200);
    const body = (await r.json()) as { table: unknown[]; summary: { links: number } };
    expect(body.table).toEqual([]);
    expect(body.summary.links).toBe(0);
  });

  for (const { w, h } of WIDTHS) {
    test(`вид ${w}: заголовок, «Здесь появятся визиты покупателей» с пояснением и кнопкой «Открыть «Все загрузки»», фильтры по умолчанию, «0 ссылок», без таблицы и прокрутки вбок, кадр`, async ({ context, page, baseURL }, testInfo) => {
      await loginAdmin(context, baseURL!);
      await openEmpty(page, w, h);
      await expect(page.getByRole("heading", { level: 1, name: HEADING })).toBeVisible();
      await expect(page.getByText(EMPTY_TEXT, { exact: true })).toBeVisible();
      const toUploads = page.getByRole("link", { name: TO_UPLOADS });
      await expect(toUploads).toBeVisible();
      await expect(toUploads).toHaveAttribute("href", "/admin/uploads");
      // фильтры: по умолчанию «все компании», агент закрыт, период 30 дней, тестовые не считаются
      await expect(filtr(page, "Компания")).toHaveValue("");
      await expect(filtr(page, "Агент")).toBeDisabled();
      await expect(filtr(page, "Период")).toHaveValue("30");
      await expect(page.getByRole("checkbox", { name: "Считать тестовые" })).not.toBeChecked();
      await expect(page.getByText("0 ссылок", { exact: true })).toBeVisible();
      await expect(page.getByRole("table", { name: HEADING }), "таблицы нет: ссылок нет").toHaveCount(0);
      await expect(page.getByRole("button", { name: "Сбросить фильтры" }), "фильтры не менялись — сбрасывать нечего").toHaveCount(0);
      const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(over, `прокрутка вбок на ширине ${w}`).toBeLessThanOrEqual(0);
      const current = page.locator('[aria-current="page"]').filter({ hasText: HEADING });
      expect(await current.count(), "пункт «Ссылки покупателей» отмечен как текущий").toBeGreaterThan(0);
      await snap(page, testInfo, w);
    });
  }

  test("действие: «Открыть «Все загрузки»» ведёт в список загрузок Админа", async ({ context, page, baseURL }) => {
    await loginAdmin(context, baseURL!);
    await openEmpty(page, 1600, 900);
    await page.getByRole("link", { name: TO_UPLOADS }).click();
    await page.waitForURL("**/admin/uploads");
    expect(new URL(page.url()).pathname).toBe("/admin/uploads");
    await expect(page.getByRole("heading", { level: 1, name: "Все загрузки" })).toBeVisible();
  });

  test("переход состояний: другой период → «Ничего не нашлось» (не «пусто впервые»); «Сбросить фильтры» возвращает «Здесь появятся визиты покупателей»", async ({ context, page, baseURL }) => {
    await loginAdmin(context, baseURL!);
    await openEmpty(page, 1600, 900);
    await filtr(page, "Период").selectOption("7");
    await expect(page.getByRole("heading", { name: "Ничего не нашлось" })).toBeVisible();
    await expect(page.getByRole("heading", { name: EMPTY_TITLE })).toHaveCount(0);
    await page.getByRole("button", { name: "Сбросить фильтры" }).click();
    await expect(page.getByRole("heading", { name: EMPTY_TITLE })).toBeVisible();
    await expect(filtr(page, "Период")).toHaveValue("30");
  });

  test("доступность: у каждой видимой кнопки и ссылки есть название; Tab ставит фокус внутрь страницы; кнопка-ссылка и меню на телефоне ≥ 44 px", async ({ context, page, baseURL }) => {
    await loginAdmin(context, baseURL!);
    for (const { w, h } of WIDTHS) {
      await openEmpty(page, w, h);
      const nameless = await page.evaluate(() =>
        Array.from(document.querySelectorAll<HTMLElement>("button, a[href], [role=button]"))
          .filter((el) => {
            const r = el.getBoundingClientRect();
            const s = getComputedStyle(el);
            return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none";
          })
          .filter((el) => !((el.getAttribute("aria-label") ?? "").trim() || (el.innerText ?? "").trim() || (el.getAttribute("title") ?? "").trim()))
          .map((el) => el.outerHTML.slice(0, 120)),
      );
      expect(nameless, `кнопки и ссылки без названия на ${w}`).toEqual([]);
      await page.keyboard.press("Tab");
      const focused = await page.evaluate(() => {
        const a = document.activeElement;
        return a && a !== document.body ? `${a.tagName}:${(a.getAttribute("aria-label") ?? a.textContent ?? "").trim().slice(0, 40)}` : "";
      });
      expect(focused, `Tab на ${w} ставит фокус на элемент`).not.toBe("");
      const link = await page.getByRole("link", { name: TO_UPLOADS }).boundingBox();
      expect(link, "кнопка «Открыть «Все загрузки»»").not.toBeNull();
      expect(link!.height, `высота кнопки на ${w}`).toBeGreaterThanOrEqual(44);
      if (w === 375) {
        const box = await page.getByRole("button", { name: "Открыть меню" }).boundingBox();
        expect(box, "кнопка меню на телефоне").not.toBeNull();
        expect(box!.width).toBeGreaterThanOrEqual(44);
        expect(box!.height).toBeGreaterThanOrEqual(44);
      }
    }
  });
});
