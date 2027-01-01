// Z3312 (план Астры №498, тип В): независимая e2e-проверка состояния «j-spisok» экрана M3 «Журнал просмотров» (Админ, `/admin/journal`) — список записей.
// Код экрана не менялся. Записи берутся НАСТОЯЩИМ путём, ничего не выдумывается и в базу напрямую не пишется: кнопка «Выгрузить в Excel» (ручка `/api/admin/uploads/export`)
// сама пишет в журнал запись «Выгрузил список в Excel: N» без загрузки (на пустой базе N = 0). Строки «с загрузкой» (переход в карточку) на пустой базе получить нельзя без
// выдуманной загрузки — они оформлены как test.fixme с причиной (см. конец файла), в сдаче перечислены.
//
// Как запускать (только Azure cpu1, свой порт, пустая тестовая база — рабочую не трогать):
//   сервер — собранное приложение (`pnpm build` в копии) с переменными: TRIAL_OWN_KEY (≥ 32 знаков, любая случайная строка), ADMIN_PHONES=<тестовый телефон>,
//   ADMIN_CODES=<тот же телефон>:<6 цифр>, DATABASE_URL — пустая база с `db/init/*.sql`; сам тест берёт пару из LK_E2E_ADMIN_PAIR="<телефон>:<6 цифр>".
//   `E2E_PORT=<свой порт> LK_E2E_ADMIN_PAIR=… pnpm exec playwright test e2e/lk/m3/j-spisok.spec.ts`
// Не задана пара — файл ПРОПУСКАЕТСЯ (test.skip с причиной, как остальные e2e/lk на своей базе): общий CI (e2e/** по долям) не даёт ни своей базы, ни пары входа, красным он становиться не должен.
// Пропуск не считается зелёным (review-checklist п. 8): приёмщик гоняет файл на cpu1 с парой и смотрит «passed», а не «skipped».
// Выгрузок на один прогон файла — не больше 4 (потолок ручки — 10 за 10 минут с одного адреса).

import { expect, test, type BrowserContext, type Locator, type Page, type TestInfo } from "@playwright/test";

const WIDTHS = [
  { w: 375, h: 667 },
  { w: 768, h: 1024 },
  { w: 1600, h: 900 },
  { w: 1920, h: 1080 },
] as const;

/** Слова настоящего экрана (`components/lk/JournalView.tsx`, `lib/admin/card-view.ts`). */
const HEADING = "Журнал просмотров";
const LEAD = "Кто и когда смотрел ссылки и ключи загрузок";
const ROW_WHAT = "Выгрузил список в Excel: 0";
const ALL_ACTIONS = "Все действия";
const NOT_FOUND = "Ничего не найдено";
const EMPTY = "Записей пока нет";

const TABLE_SEL = `table[aria-label="${HEADING}"], [role=grid][aria-label="${HEADING}"], [role=table][aria-label="${HEADING}"]`;

type Journal = { items: { id: number; at: string; action: string; jobId: string | null; short: string | null; partnerName: string | null; count: number | null }[]; total: number; page: number; pages: number };

function adminPair(): { phone: string; code: string } {
  const pair = process.env.LK_E2E_ADMIN_PAIR ?? "";
  const i = pair.lastIndexOf(":");
  const phone = pair.slice(0, i);
  const code = pair.slice(i + 1);
  if (i < 1 || !/^\d{6}$/.test(code)) {
    throw new Error("j-spisok: не задан LK_E2E_ADMIN_PAIR=<тестовый телефон>:<6 цифр> — тестовый сервер Админа поднимают по шапке файла (ADMIN_PHONES, ADMIN_CODES, TRIAL_OWN_KEY, пустая база)");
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

/**
 * GET с cookie входа, подставленной заголовком. Cookie входа помечена `Secure`: запросная часть Playwright (`context.request`) не шлёт такие cookie на `http://` (даже на 127.0.0.1),
 * а настоящий браузер шлёт — поэтому страницы через `page` работают, а ручки и `context.request` без этого без входа отвечали бы 404 (Z3312, найдено прогоном).
 */
async function authGet(context: BrowserContext, url: string) {
  const c = (await context.cookies()).find((x) => x.name === "lk_admin");
  return context.request.get(url, { headers: c ? { cookie: `lk_admin=${c.value}` } : {} });
}

const journal = async (context: BrowserContext, base: string, qs = ""): Promise<Journal> => {
  const r = await authGet(context, `${base}/api/admin/views${qs}`);
  expect(r.status(), "журнал по ручке").toBe(200);
  return (await r.json()) as Journal;
};

/** Гарантирует, что в журнале есть хотя бы 2 записи, — настоящими выгрузками (не больше 3 за прогон файла). */
async function seedJournal(context: BrowserContext, base: string): Promise<void> {
  for (let i = 0; i < 3; i += 1) {
    if ((await journal(context, base)).total >= 2) return;
    const r = await authGet(context, `${base}/api/admin/uploads/export`);
    expect(r.status(), "выгрузка в Excel (пишет запись в журнал)").toBe(200);
  }
  expect((await journal(context, base)).total, "после выгрузок в журнале есть записи").toBeGreaterThanOrEqual(2);
}

/** Только видимое: при ширине ≥768 на странице таблица, при меньшей — карточки; второй вариант лежит в разметке скрытым. */
const seen = (l: Locator): Locator => l.filter({ visible: true });
/** Выбор действия — по роли и имени «Действие» (проверяет и подпись списка; на странице два экземпляра — для ПК и телефона, виден один). */
const actionSelect = (page: Page): Locator => seen(page.getByRole("combobox", { name: "Действие" })).first();

async function openJournal(page: Page, w: number, h: number): Promise<void> {
  await page.setViewportSize({ width: w, height: h });
  const r = await page.goto("/admin/journal", { waitUntil: "networkidle" });
  expect(r?.status(), "страница открылась").toBe(200);
  await expect(page.getByRole("heading", { level: 1, name: HEADING })).toBeVisible();
  await expect(seen(page.getByText(ROW_WHAT, { exact: true })).first(), "список записей показан").toBeVisible();
}

const snap = async (page: Page, testInfo: TestInfo, w: number) => {
  const path = testInfo.outputPath(`j-spisok-${w}.png`);
  await page.screenshot({ path, fullPage: true });
  await testInfo.attach(`j-spisok-${w}`, { path, contentType: "image/png" });
};

test.describe.configure({ mode: "serial" });
test.skip(!process.env.LK_E2E_ADMIN_PAIR, "нет LK_E2E_ADMIN_PAIR=<телефон>:<6 цифр>: нужен свой сервер Админа на пустой тестовой базе (см. шапку файла); пропуск ≠ зелёный");

test.describe("M3 «Журнал просмотров» · j-spisok (список записей)", () => {
  test("права: без входа и с чужой cookie ни страницы, ни ручки нет (404), неверный код не пускает, верный — пускает", async ({ browser, baseURL }) => {
    const base = baseURL!;
    const anon = await browser.newContext({ baseURL: base, storageState: { cookies: [], origins: [] } });
    expect((await anon.request.get(`${base}/admin/journal`)).status(), "страница без входа").toBe(404);
    expect((await anon.request.get(`${base}/api/admin/views`)).status(), "ручка без входа").toBe(404);
    await anon.addCookies([{ name: "lk_admin", value: "9999999999999.podmena.00", url: base }]);
    expect((await anon.request.get(`${base}/admin/journal`)).status(), "страница с чужой cookie").toBe(404);
    expect((await anon.request.get(`${base}/api/admin/views`)).status(), "ручка с чужой cookie").toBe(404);
    const { phone } = adminPair();
    const bad = await anon.request.post(`${base}/admin/enter`, {
      headers: { "content-type": "application/json", origin: base },
      data: { action: "verify", phone, code: "000000", kind: "perm" },
    });
    expect([401, 429], "неверный код").toContain(bad.status());
    expect((await anon.cookies()).some((c) => c.name === "lk_admin" && c.value.length > 30 && !c.value.includes("podmena"))).toBe(false);
    await anon.close();

    const ok = await browser.newContext({ baseURL: base, storageState: { cookies: [], origins: [] } });
    await loginAdmin(ok, base);
    expect((await authGet(ok, `${base}/admin/journal`)).status(), "страница после входа").toBe(200);
    await ok.close();
  });

  test("данные: выгрузка в Excel пишет запись; в ответе журнала — действие export, без загрузки и партнёра, число строк 0; новые записи сверху (на нескольких записях)", async ({ context, baseURL }) => {
    const base = baseURL!;
    await loginAdmin(context, base);
    // порядок проверяем, когда записей НЕ меньше двух: на одной записи «новые сверху» пусто (выживал разворот order by at asc)
    await seedJournal(context, base);
    const prior = await journal(context, base);
    expect(prior.items.length, "для проверки порядка нужно 2 и больше записей").toBeGreaterThanOrEqual(2);
    const maxBefore = Math.max(...prior.items.map((i) => i.id));
    const before = prior.total;
    const r = await authGet(context, `${base}/api/admin/uploads/export`);
    expect(r.status(), "выгрузка в Excel").toBe(200);
    const after = await journal(context, base);
    expect(after.total, "запись добавилась ровно одна").toBe(before + 1);
    expect(after.items[0], "новая запись — первая").toMatchObject({ action: "export", jobId: null, short: null, partnerName: null, count: 0 });
    expect(after.items[0]!.id, "первая — самая новая: её номер больше всех прежних").toBeGreaterThan(maxBefore);
    const ids = after.items.map((i) => i.id);
    expect(ids, "номера записей строго убывают (от новых к старым)").toEqual([...ids].sort((a, b) => b - a));
    expect(new Set(ids).size, "номера не повторяются").toBe(ids.length);
    const times = after.items.map((i) => Date.parse(i.at));
    expect(times, "время записей не растёт сверху вниз").toEqual([...times].sort((a, b) => b - a));
    // фильтр по действию в ручке: «export» оставляет выгрузки, «open» — ни одной (карточек никто не открывал)
    const onlyExport = await journal(context, base, "?action=export");
    expect(onlyExport.items.length).toBeGreaterThan(0);
    expect(onlyExport.items.every((i) => i.action === "export")).toBe(true);
    expect((await journal(context, base, "?action=open")).total, "открытых карточек нет").toBe(0);
  });

  for (const { w, h } of WIDTHS) {
    test(`вид ${w}: заголовок и подпись, запись «Выгрузил список в Excel: 0»${w >= 768 ? " в таблице «Когда · Кто · Что сделал · Загрузка · Партнёр», счётчик и «Показано»" : " карточкой «Весь список»"}, фильтры, без горизонтальной прокрутки, кадр`, async ({ context, page, baseURL }, testInfo) => {
      const base = baseURL!;
      await loginAdmin(context, base);
      await seedJournal(context, base);
      const total = (await journal(context, base)).total;
      await openJournal(page, w, h);
      await expect(page.getByText(LEAD, { exact: true })).toBeVisible();
      await expect(seen(page.getByPlaceholder("Загрузка или партнёр")).first(), "поле поиска").toBeVisible();
      await expect(actionSelect(page), "выбор действия").toBeVisible();
      await expect(page.getByText(EMPTY, { exact: true }), "это не пустой журнал").toHaveCount(0);
      if (w >= 768) {
        // react-aria рисует таблицу как grid (или table) со строкой-заголовком: допускаем обе роли
        const table = page.locator(TABLE_SEL).filter({ visible: true });
        await expect(table).toHaveCount(1);
        for (const head of ["Когда", "Кто", "Что сделал", "Загрузка", "Партнёр"]) await expect(table.locator("th, [role=columnheader]").filter({ hasText: head }).first()).toBeVisible();
        const first = table.locator("tbody tr, [role=row]").filter({ hasText: ROW_WHAT }).first();
        const cells = first.locator("td, th, [role=gridcell], [role=cell], [role=rowheader]");
        await expect(cells).toHaveCount(5);
        await expect(cells.nth(1)).toHaveText("Владелец");
        await expect(cells.nth(2)).toHaveText(ROW_WHAT);
        await expect(cells.nth(3), "загрузки нет — прочерк, не ссылка").toHaveText("—");
        await expect(cells.nth(4)).toHaveText("—");
        await expect(first.getByRole("link"), "строка без загрузки никуда не ведёт").toHaveCount(0);
        await expect(page.getByText(`Показано 1–${Math.min(20, total)} из ${total}`, { exact: true })).toBeVisible();
      } else {
        await expect(page.locator(TABLE_SEL).filter({ visible: true }), "на телефоне таблицы нет — карточки").toHaveCount(0);
        const card = seen(page.getByText(ROW_WHAT, { exact: true })).first();
        await expect(card).toBeVisible();
        await expect(seen(page.getByText(/Весь список/)).first(), "запись без загрузки подписана «Весь список»").toBeVisible();
      }
      const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(over, `прокрутка вбок на ширине ${w}`).toBeLessThanOrEqual(0);
      const current = page.locator('[aria-current="page"]').filter({ hasText: HEADING });
      expect(await current.count(), "пункт «Журнал просмотров» отмечен как текущий").toBeGreaterThan(0);
      await snap(page, testInfo, w);
    });
  }

  test("действия: поиск по несуществующему номеру → «Ничего не найдено» и «Сбросить фильтры» возвращает список; фильтр «Открыл карточку» → пусто, «Все действия» → список", async ({ context, page, baseURL }) => {
    const base = baseURL!;
    await loginAdmin(context, base);
    await seedJournal(context, base);
    await openJournal(page, 1600, 900);
    const search = seen(page.getByPlaceholder("Загрузка или партнёр")).first();
    await search.fill("zzzzzz-net-takogo");
    await expect(seen(page.getByText(NOT_FOUND, { exact: true })).first()).toBeVisible();
    await expect(seen(page.getByText(ROW_WHAT, { exact: true })), "строк при поиске без совпадений нет").toHaveCount(0);
    await seen(page.getByRole("button", { name: "Сбросить фильтры" })).first().click();
    await expect(search).toHaveValue("");
    await expect(seen(page.getByText(ROW_WHAT, { exact: true })).first()).toBeVisible();

    const select = actionSelect(page);
    await select.selectOption({ label: "Открыл карточку" });
    await expect(seen(page.getByText(NOT_FOUND, { exact: true })).first()).toBeVisible();
    await select.selectOption({ label: ALL_ACTIONS });
    await expect(seen(page.getByText(ROW_WHAT, { exact: true })).first()).toBeVisible();
    await select.selectOption({ label: "Выгрузил список в Excel" });
    await expect(seen(page.getByText(ROW_WHAT, { exact: true })).first()).toBeVisible();
  });

  test("доступность: у каждой видимой кнопки и ссылки есть название; поле поиска и список «Действие» подписаны; Tab ставит фокус на поле поиска; на телефоне кнопка меню ≥ 44 px", async ({ context, page, baseURL }) => {
    const base = baseURL!;
    await loginAdmin(context, base);
    await seedJournal(context, base);
    for (const { w, h } of WIDTHS) {
      await openJournal(page, w, h);
      const nameless = await page.evaluate(() =>
        Array.from(document.querySelectorAll<HTMLElement>("button, a[href], [role=button], input, select"))
          .filter((el) => {
            const r = el.getBoundingClientRect();
            const s = getComputedStyle(el);
            return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none";
          })
          .filter((el) => !((el.getAttribute("aria-label") ?? "").trim() || (el.innerText ?? "").trim() || (el.getAttribute("title") ?? "").trim() || (el.getAttribute("placeholder") ?? "").trim()))
          .map((el) => el.outerHTML.slice(0, 120)),
      );
      expect(nameless, `кнопки, ссылки и поля без названия на ${w}`).toEqual([]);
      await expect(seen(page.getByRole("textbox", { name: "Номер загрузки или партнёр" })).first(), `поле поиска подписано на ${w}`).toBeVisible();
      await expect(actionSelect(page), `список «Действие» подписан на ${w}`).toBeVisible();
      let reached = false;
      for (let i = 0; i < 25 && !reached; i += 1) {
        await page.keyboard.press("Tab");
        reached = await seen(page.getByPlaceholder("Загрузка или партнёр")).first().evaluate((el) => el === document.activeElement);
      }
      expect(reached, `Tab на ${w} доходит до поля поиска`).toBe(true);
      if (w === 375) {
        const box = await page.getByRole("button", { name: "Открыть меню" }).boundingBox();
        expect(box, "кнопка меню на телефоне").not.toBeNull();
        expect(box!.width).toBeGreaterThanOrEqual(44);
        expect(box!.height).toBeGreaterThanOrEqual(44);
      }
    }
  });

  // Сверка с макетом (maket-vse/sverka-en-dannye/izvlecheno.json, ключ m3, состояние j-spisok): слова экрана выше взяты с настоящего экрана, макет говорит иначе.
  // Сами слова экрана не менялись (решение дизайна — не автора спеки), поэтому различия записаны как test.fixme с причиной; когда макет и экран сойдутся — включить проверку слов макета.
  test.fixme("макет: подпись под заголовком «Кто и когда смотрел ссылки.» (на экране: «Кто и когда смотрел ссылки и ключи загрузок»)", async () => {
    /* причина: экран и макет расходятся — решение дизайна */
  });
  test.fixme("макет: действие «Показал ссылку менеджера» (на экране: «Показал ссылку агента»)", async () => {
    /* причина: экран и макет расходятся — решение дизайна */
  });
  test.fixme("макет: список действий подписан «Действие: все» (на экране: «Все действия»)", async () => {
    /* причина: экран и макет расходятся — решение дизайна */
  });
  test.fixme("макет: счётчик «1–20 из 342» (на экране: «Показано 1–20 из 342»)", async () => {
    /* причина: экран и макет расходятся — решение дизайна */
  });
  test.fixme("макет: в колонке «Кто» пример «Админ · Ольга» и внизу «Назад / 1 из 18 / Вперёд» (на экране: «Владелец» и «Показано …» без кнопок страниц на малом списке)", async () => {
    /* причина: пример данных и страницы по 20 — экран и макет расходятся, 21+ запись без выдуманных данных не получить */
  });

  // На пустой тестовой базе нет ни одной загрузки, а строку «с загрузкой» (открыл карточку, показал ссылку, скопировал) пишет только работа с настоящей загрузкой.
  // Создавать загрузку руками или писать в журнал напрямую — это выдуманные данные (запрещено заданием). Когда на стенде будет настоящая загрузка, тесты ниже включить.
  test.fixme("строка с загрузкой: номер — ссылка, строка целиком ведёт в карточку `/admin/uploads/<номер>`, в колонке «Партнёр» — имя партнёра или «Свободная проба»", async () => {
    /* причина: нужна настоящая загрузка в базе (её создаёт пробный путь /try с ключом), на пустой базе её нет */
  });
  test.fixme("страницы по 20: при 21+ записях видна пагинация, вторая страница показывает остаток, «Показано 21–N из N»", async () => {
    /* причина: 21+ записей журнала без выдуманных данных не получить — выгрузка ограничена 10 в 10 минут с одного адреса */
  });
});
