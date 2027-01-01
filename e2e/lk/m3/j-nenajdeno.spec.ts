import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import { signAdminToken, ADMIN_COOKIE } from "@/lib/admin/session";
import { TRIAL_DB, TRIAL_ETAZHI_BASE, TRIAL_ETAZHI_OWN_KEY } from "../../trial-env";

// Z3316 (план Астры № 504, тип В, M3, состояние j-nenajdeno): «Админ → Журнал просмотров», поиск ничего не нашёл.
// Независимая проверка уже работающего экрана `components/lk/JournalView.tsx` (страница `/admin/journal`, ручка `/api/admin/views`): код экрана не менялся.
// Состояние получается без выдуманных данных: в поиск вводится строка, которой не может быть ни в одной записи (номер загрузки или партнёр), — журнал
// отвечает «0», экран показывает «Ничего не найдено»; что лежит в тестовой базе, не важно (пустая — тоже подходит).
// Свой сервер — тот же, что у e2e/trial-etazhi.spec.ts (порт 3002, ключ владельца известен → подписываем cookie «Админ» тем же кодом, что сервер), тестовая база —
// TEST_DATABASE_URL. Без неё — пропуск (как у остальных проверок на базе); на cpu1 базы нет → «пропущено», а не «прошло».
// Кадры на каждую ширину — в папку отчёта Playwright (`test-results/…/j-nenajdeno-<ширина>.png`, они же вложены в отчёт).
// Запуск (cpu1 не имеет базы; настоящий — job e2e в CI): bash ~/remlab-logs/na-azure pnpm exec playwright test e2e/lk/m3/j-nenajdeno.spec.ts
test.skip(!TRIAL_DB, "нужна TEST_DATABASE_URL");

const BASE = TRIAL_ETAZHI_BASE;
const OWN_ENV = { TRIAL_OWN_KEY: TRIAL_ETAZHI_OWN_KEY } as unknown as NodeJS.ProcessEnv;
const CHAS = 60 * 60 * 1000;
const WIDTHS = [375, 768, 1600, 1920] as const;
/** Строка, которой нет ни в номере загрузки, ни в названии партнёра (латиница + метка времени: партнёры и номера загрузок так не называются). */
const NET_TAKOGO = `zz-net-takogo-${Date.now()}`;
const PATH = "/admin/journal";

const cookieValue = (now = Date.now()): string => {
  const v = signAdminToken(now, OWN_ENV);
  if (!v) throw new Error("ключ владельца теста короче 32 знаков — cookie не подписать");
  return v;
};
const loginAs = async (ctx: BrowserContext, value: string): Promise<void> => {
  await ctx.addCookies([{ name: ADMIN_COOKIE, value, url: BASE }]);
};
const okno = (page: Page) => ({
  zagolovok: page.getByRole("heading", { level: 1, name: "Журнал просмотров" }),
  poisk: page.getByRole("textbox", { name: "Номер загрузки или партнёр" }),
  deistvie: page.getByRole("combobox", { name: "Действие" }),
  nichego: page.getByText("Ничего не найдено").filter({ visible: true }),
  sbros: page.getByRole("button", { name: "Сбросить фильтры" }),
});
const bezGorizontalnojProkrutki = async (page: Page): Promise<void> => {
  const r = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
  expect(r.sw, `горизонтальная прокрутка: ширина страницы ${r.sw} > окна ${r.cw}`).toBeLessThanOrEqual(r.cw + 1);
};

test.describe("M3 · журнал просмотров · «Ничего не найдено» (j-nenajdeno)", () => {
  test("права: без входа, с чужой, битой и просроченной cookie — 404; владелец — видит", async ({ browser, request }) => {
    // без входа: страница и ручка «нет такой страницы»
    const ctx0 = await browser.newContext({ storageState: "e2e/cookies-seen.json" });
    const p0 = await ctx0.newPage();
    expect((await p0.goto(BASE + PATH))!.status(), "без входа страница журнала").toBe(404);
    expect((await request.get(`${BASE}/api/admin/views?q=${NET_TAKOGO}`)).status(), "без входа ручка журнала").toBe(404);
    await ctx0.close();
    // подделка подписи, просрочка (вход живёт 2 ч), чужой ключ — всё то же 404
    const nastoyashaya = cookieValue();
    const podpis = nastoyashaya.slice(-64);
    const plohie: Record<string, string> = {
      "подпись испорчена": nastoyashaya.slice(0, -64) + (podpis[0] === "0" ? "1" : "0") + podpis.slice(1),
      "вход просрочен (3 ч назад)": cookieValue(Date.now() - 3 * CHAS),
      "мусор вместо cookie": "abc",
      "подписано чужим ключом": signAdminToken(Date.now(), { TRIAL_OWN_KEY: "Chuzhoj0Klyuch0123456789abcdefABCDEFghij" } as unknown as NodeJS.ProcessEnv)!,
    };
    for (const [imya, znachenie] of Object.entries(plohie)) {
      const ctx = await browser.newContext({ storageState: "e2e/cookies-seen.json" });
      await loginAs(ctx, znachenie);
      const p = await ctx.newPage();
      expect((await p.goto(BASE + PATH))!.status(), `страница: ${imya}`).toBe(404);
      expect((await ctx.request.get(`${BASE}/api/admin/views?q=${NET_TAKOGO}`)).status(), `ручка: ${imya}`).toBe(404);
      await ctx.close();
    }
    // владелец — страница открывается, ручка отвечает «0 записей» на несуществующий номер
    const ctx1 = await browser.newContext({ storageState: "e2e/cookies-seen.json" });
    await loginAs(ctx1, nastoyashaya);
    const p1 = await ctx1.newPage();
    expect((await p1.goto(BASE + PATH))!.status(), "владелец: страница").toBe(200);
    await expect(okno(p1).zagolovok).toBeVisible();
    const r = await ctx1.request.get(`${BASE}/api/admin/views?q=${NET_TAKOGO}`);
    expect(r.status(), "владелец: ручка").toBe(200);
    const d = (await r.json()) as { total: number; items: unknown[] };
    expect(d.total).toBe(0);
    expect(d.items).toHaveLength(0);
    await ctx1.close();
  });

  test("состояние: поиск без совпадений → «Ничего не найдено», нет строк, сброс возвращает фильтры", async ({ browser }) => {
    const ctx = await browser.newContext({ storageState: "e2e/cookies-seen.json", viewport: { width: 1600, height: 900 } });
    await loginAs(ctx, cookieValue());
    const page = await ctx.newPage();
    await page.goto(BASE + PATH);
    const o = okno(page);
    await expect(o.zagolovok).toBeVisible();
    // до поиска фильтров нет: ни «Ничего не найдено», ни кнопки сброса
    await expect(o.nichego).toHaveCount(0);
    await expect(o.sbros).toHaveCount(0);
    await o.poisk.fill(NET_TAKOGO);
    await expect(o.deistvie).toHaveValue("all");
    await o.deistvie.selectOption("open");      // действие — не «Все»: сброс обязан вернуть и его (круг 3, p8: j8/j6)
    await expect(o.deistvie).toHaveValue("open");
    await expect(o.nichego).toBeVisible();   // поиск ждёт 350 мс, дальше запрос — ожидание автоматическое
    await expect(o.poisk).toHaveValue(NET_TAKOGO);
    await expect(page.getByText("Измените номер или действие — или сбросьте фильтры.").filter({ visible: true })).toBeVisible();
    await expect(page.getByText("Показано 0", { exact: true })).toBeVisible();
    await expect(page.getByRole("table", { name: "Журнал просмотров" })).toHaveCount(0);      // строк нет
    await expect(o.sbros).toBeVisible();
    // действие: «Сбросить фильтры» — поиск пуст, действие «Все действия», «Ничего не найдено» ушло
    await o.sbros.click();
    await expect(o.poisk).toHaveValue("");
    await expect(o.deistvie).toHaveValue("all");
    await expect(o.deistvie.locator("option:checked")).toHaveText("Все действия");
    await expect(o.nichego).toHaveCount(0);
    await expect(o.sbros).toHaveCount(0);
    await ctx.close();
  });

  test("ссылка «Весь журнал» из карточки: ?q=<номер> открывает журнал сразу с этим номером и тем же состоянием", async ({ browser }) => {
    const ctx = await browser.newContext({ storageState: "e2e/cookies-seen.json", viewport: { width: 1600, height: 900 } });
    await loginAs(ctx, cookieValue());
    const page = await ctx.newPage();
    await page.goto(`${BASE}${PATH}?q=${NET_TAKOGO}`);
    const o = okno(page);
    await expect(o.poisk).toHaveValue(NET_TAKOGO);
    await expect(o.nichego).toBeVisible();
    await ctx.close();
  });

  test("доступность: у поиска и действия есть названия, «Сбросить фильтры» достаётся с клавиатуры, фокус виден, Enter сбрасывает", async ({ browser }) => {
    const ctx = await browser.newContext({ storageState: "e2e/cookies-seen.json", viewport: { width: 1600, height: 900 } });
    await loginAs(ctx, cookieValue());
    const page = await ctx.newPage();
    await page.goto(`${BASE}${PATH}?q=${NET_TAKOGO}`);
    const o = okno(page);
    await expect(o.nichego).toBeVisible();
    // названия: поле, список и кнопка находятся по имени (не по тексту внутри)
    await expect(o.poisk).toBeVisible();
    await expect(o.deistvie).toBeVisible();
    await expect(o.sbros).toHaveAccessibleName("Сбросить фильтры");
    // заголовок экрана — один (для чтения с экрана)
    await expect(o.zagolovok).toHaveCount(1);
    // с клавиатуры: от поиска табом до кнопки не более 6 нажатий
    await o.poisk.focus();
    let dostali = false;
    for (let i = 0; i < 6 && !dostali; i += 1) {
      await page.keyboard.press("Tab");
      dostali = await o.sbros.evaluate((el) => el === document.activeElement);
    }
    expect(dostali, "кнопка «Сбросить фильтры» не достаётся Tab-ом за 6 нажатий").toBe(true);
    await expect(o.sbros).toBeFocused();
    const kontur = await o.sbros.evaluate((el) => {
      const s = getComputedStyle(el);
      return { outline: s.outlineStyle !== "none" && parseFloat(s.outlineWidth) > 0, shadow: s.boxShadow !== "none" };
    });
    expect(kontur.outline || kontur.shadow, "у кнопки в фокусе нет видимого контура").toBe(true);
    await page.keyboard.press("Enter");
    await expect(o.poisk).toHaveValue("");
    await expect(o.nichego).toHaveCount(0);
    await ctx.close();
  });

  for (const w of WIDTHS) {
    test(`ширина ${w}: состояние видно целиком, без горизонтальной прокрутки, кнопка сброса нажимается; кадр`, async ({ browser }, testInfo) => {
      const ctx = await browser.newContext({ storageState: "e2e/cookies-seen.json", viewport: { width: w, height: w < 768 ? 667 : 900 } });
      await loginAs(ctx, cookieValue());
      const page = await ctx.newPage();
      await page.goto(`${BASE}${PATH}?q=${NET_TAKOGO}`);
      const o = okno(page);
      await expect(o.nichego).toBeVisible();
      await expect(o.sbros).toBeVisible();
      await expect(o.poisk).toBeVisible();
      await bezGorizontalnojProkrutki(page);
      const kn = (await o.sbros.boundingBox())!;
      const okn = page.viewportSize()!;
      expect(kn.x, "кнопка левее окна").toBeGreaterThanOrEqual(0);
      expect(kn.x + kn.width, "кнопка правее окна").toBeLessThanOrEqual(okn.width + 1);
      if (w < 768) expect(kn.height, "на телефоне кнопка ниже 44 px").toBeGreaterThanOrEqual(44);
      const put = testInfo.outputPath(`j-nenajdeno-${w}.png`);
      await page.screenshot({ path: put, fullPage: true });
      await testInfo.attach(`j-nenajdeno-${w}`, { path: put, contentType: "image/png" });
      await ctx.close();
    });
  }
});
