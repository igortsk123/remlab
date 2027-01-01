// Z3298 (план Астры №477, тип В): независимая e2e-проверка состояния «u-pusto» экрана M3 «Все загрузки» (Админ, `/admin/uploads`) — «загрузок пока нет».
// Код экрана не менялся. Состояние получается на ПУСТОЙ тестовой базе, ничего не выдумывается: список сам пуст, пока никто ничего не загрузил.
//
// Как запускать (только Azure cpu1, свой порт, пустая тестовая база — рабочую не трогать):
//   сервер — собранное приложение (`pnpm build` в копии) с переменными: TRIAL_OWN_KEY (≥ 32 знаков, любая случайная строка), ADMIN_PHONES=<тестовый телефон>,
//   ADMIN_CODES=<тот же телефон>:<6 цифр>, DATABASE_URL — пустая база с `db/init/*.sql`; сам тест берёт пару из LK_E2E_ADMIN_PAIR="<телефон>:<6 цифр>".
//   `E2E_PORT=<свой порт> LK_E2E_ADMIN_PAIR=… pnpm exec playwright test e2e/lk/m3/u-pusto.spec.ts`
// Не задана пара — тест ПАДАЕТ с понятной причиной (а не «пропущен»: пропуск не считается зелёным, review-checklist п. 8).

import { expect, test, type BrowserContext, type Page, type TestInfo } from "@playwright/test";

const WIDTHS = [
  { w: 375, h: 667 },
  { w: 768, h: 1024 },
  { w: 1600, h: 900 },
  { w: 1920, h: 1080 },
] as const;

/** Слова настоящего экрана (`components/lk/UploadsView.tsx`): заголовок, пустое место, пояснение. */
const HEADING = "Все загрузки";
const EMPTY_TITLE = "Загрузок пока нет";
const EMPTY_TEXT = "Здесь появятся планировки, как только их загрузят.";

function adminPair(): { phone: string; code: string } {
  const pair = process.env.LK_E2E_ADMIN_PAIR ?? "";
  const i = pair.lastIndexOf(":");
  const phone = pair.slice(0, i);
  const code = pair.slice(i + 1);
  if (i < 1 || !/^\d{6}$/.test(code)) {
    throw new Error("u-pusto: не задан LK_E2E_ADMIN_PAIR=<тестовый телефон>:<6 цифр> — тестовый сервер Админа поднимают по шапке файла (ADMIN_PHONES, ADMIN_CODES, TRIAL_OWN_KEY, пустая база)");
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

async function openEmpty(page: Page, w: number, h: number): Promise<void> {
  await page.setViewportSize({ width: w, height: h });
  const r = await page.goto("/admin/uploads", { waitUntil: "networkidle" });
  expect(r?.status(), "страница открылась").toBe(200);
  // текст стоит в вёрстке дважды (таблица для ПК и карточки для телефона, одна из них скрыта) — видимой должна быть ровно одна
  await expect(page.getByText(EMPTY_TITLE, { exact: true }).locator("visible=true")).toHaveCount(1);
}

const snap = async (page: Page, testInfo: TestInfo, w: number) => {
  const path = testInfo.outputPath(`u-pusto-${w}.png`);
  await page.screenshot({ path, fullPage: true });
  await testInfo.attach(`u-pusto-${w}`, { path, contentType: "image/png" });
};

test.describe("M3 «Все загрузки» · u-pusto (загрузок пока нет)", () => {
  test("права: без входа и с чужой cookie экрана и списка нет (404), неверный код не пускает, верный — пускает", async ({ browser, baseURL }) => {
    const base = baseURL!;
    const anon = await browser.newContext({ baseURL: base, storageState: { cookies: [], origins: [] } });
    expect((await anon.request.get(`${base}/admin/uploads`)).status(), "страница без входа").toBe(404);
    expect((await anon.request.get(`${base}/api/admin/uploads`)).status(), "список без входа").toBe(404);
    await anon.addCookies([{ name: "lk_admin", value: "9999999999999.podelka.00", url: base }]);
    expect((await anon.request.get(`${base}/admin/uploads`)).status(), "страница с чужой cookie").toBe(404);
    expect((await anon.request.get(`${base}/api/admin/uploads`)).status(), "список с чужой cookie").toBe(404);
    const { phone } = adminPair();
    const bad = await anon.request.post(`${base}/admin/enter`, {
      headers: { "content-type": "application/json", origin: base },
      data: { action: "verify", phone, code: "000000", kind: "perm" },
    });
    expect([401, 429], "неверный код").toContain(bad.status());
    expect((await anon.cookies()).some((c) => c.name === "lk_admin" && c.value.length > 30 && !c.value.includes("podelka"))).toBe(false);
    await anon.close();

    const ok = await browser.newContext({ baseURL: base, storageState: { cookies: [], origins: [] } });
    await loginAdmin(ok, base);
    expect((await ok.request.get(`${base}/admin/uploads`, { headers: await adminCookie(ok) })).status(), "страница после входа").toBe(200);
    expect((await ok.request.get(`${base}/api/admin/uploads`, { headers: await adminCookie(ok) })).status(), "список после входа").toBe(200);
    await ok.close();
  });

  test("данные: на пустой базе список пуст (ни строк, ни итога), «за 30 дней» — ноль", async ({ context, baseURL }) => {
    await loginAdmin(context, baseURL!);
    const r = await context.request.get(`${baseURL}/api/admin/uploads`, { headers: await adminCookie(context) });
    expect(r.status()).toBe(200);
    const body = (await r.json()) as { items: unknown[]; total: number; stats: { n30: number; today: number } };
    expect(body.items).toEqual([]);
    expect(body.total).toBe(0);
    expect(body.stats.n30).toBe(0);
    expect(body.stats.today).toBe(0);
  });

  for (const { w, h } of WIDTHS) {
    test(`вид ${w}: заголовок, «Загрузок пока нет» и пояснение, без таблицы и «Выгрузить в Excel», без горизонтальной прокрутки, кадр`, async ({ context, page, baseURL }, testInfo) => {
      await loginAdmin(context, baseURL!);
      await openEmpty(page, w, h);
      await expect(page.getByRole("heading", { level: 1, name: HEADING })).toBeVisible();
      await expect(page.getByText(EMPTY_TEXT, { exact: true }).locator("visible=true")).toHaveCount(1);
      await expect(page.getByRole("table", { name: "Загрузки" }), "таблицы нет: строк нет").toHaveCount(0);
      await expect(page.getByRole("button", { name: "Сбросить фильтры" }), "фильтров нет — сбрасывать нечего").toHaveCount(0);
      await expect(page.getByText("Выгрузить в Excel"), "пустой список выгружать нечего").toHaveCount(0);
      // пояснение про журнал: показано на ПК, скрыто на телефоне (`hidden md:block`, граница 768)
      const note = page.locator("p.note");
      if (w >= 768) await expect(note.first()).toBeVisible();
      else await expect(note.first()).toBeHidden();
      // без горизонтальной прокрутки
      const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(over, `прокрутка вбок на ширине ${w}`).toBeLessThanOrEqual(0);
      // текущий раздел отмечен в меню
      const current = page.locator('[aria-current="page"]').filter({ hasText: HEADING });
      expect(await current.count(), "пункт «Все загрузки» отмечен как текущий").toBeGreaterThan(0);
      await snap(page, testInfo, w);
    });
  }

  test("доступность: у каждой видимой кнопки и ссылки есть название; Tab ставит фокус внутрь страницы; на телефоне кнопка меню ≥ 44 px", async ({ context, page, baseURL }) => {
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
      if (w === 375) {
        const box = await page.getByRole("button", { name: "Открыть меню" }).boundingBox();
        expect(box, "кнопка меню на телефоне").not.toBeNull();
        expect(box!.width).toBeGreaterThanOrEqual(44);
        expect(box!.height).toBeGreaterThanOrEqual(44);
      }
    }
  });
});
