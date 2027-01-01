// Z3320 (план Астры №510, тип В): независимая e2e-проверка состояния «s-svodka» экрана M3 «Ссылки покупателей» (Админ, `/admin/ssylki-pokupatelej`) — сводка: плитки, воронка, визиты по дням, таблица ссылок.
// Код экрана не менялся.
//
// ЧТО ПОЛУЧАЕТСЯ НА ПУСТОЙ ТЕСТОВОЙ БАЗЕ, А ЧТО НЕТ. Экран показывает сводку (`modeOf` = "data"), только если есть хотя бы одна опубликованная ссылка покупателя (`table.length > 0 || summary.links > 0`).
// Ссылка рождается у настоящей загрузки (пробный путь /try, ключ, публикация), визиты — от настоящего покупателя. Создавать их руками или писать в базу напрямую — это выдуманные данные
// (запрещено заданием). Поэтому здесь РЕАЛЬНО проверяется то, что верно для экрана в любом состоянии и видно на пустой базе: права, форма ответа ручки (нули и пустые списки, но все ступени воронки и 14 дней),
// каркас экрана (заголовок, подпись, фильтры, 4 ширины без прокрутки вбок, доступность, кадры). Сам вид «сводка с данными» (плитки с числами, воронка, график, таблица, «Показать ещё», плашки
// «данных мало» / «больше потолка», переход в карточку ссылки) — в test.fixme с причиной в конце файла; в сдаче они перечислены.
//
// Как запускать (только Azure cpu1, свой порт, пустая тестовая база — рабочую не трогать):
//   сервер — собранное приложение (`pnpm build` в копии) с переменными: TRIAL_OWN_KEY (≥ 32 знаков, любая случайная строка), ADMIN_PHONES=<тестовый телефон>,
//   ADMIN_CODES=<тот же телефон>:<6 цифр>, DATABASE_URL — пустая база с `db/init/*.sql`; сам тест берёт пару из LK_E2E_ADMIN_PAIR="<телефон>:<6 цифр>".
//   `E2E_PORT=<свой порт> LK_E2E_ADMIN_PAIR=… pnpm exec playwright test e2e/lk/m3/s-svodka.spec.ts`
// ПРОГОНЯТЬ НА СВЕЖЕЙ БАЗЕ: каждый запуск — новая пустая база с `db/init/*.sql` (и сервер на ней). Повтор на той же базе может упасть (замечено приёмкой Z3320-priemka2): ожидания («0 ссылок», нули в ответе ручки,
// вход после проверки неверного кода) рассчитаны на нетронутую базу. Для поломок/повторов — заводить базу заново перед каждым прогоном.
// Не задана пара — файл ПРОПУСКАЕТСЯ (test.skip, как e2e/lk/m4/kategorii.spec.ts): общий прогон e2e в CI Админа не поднимает и пару не задаёт (вердикт c8, Z3320 круг 5).
// Пропуск ≠ зелёный: приёмка гоняет с парой по шапке. Пара задана, но битая — тест падает с понятной причиной.

import { expect, test, type BrowserContext, type Page, type TestInfo } from "@playwright/test";

const WIDTHS = [
  { w: 375, h: 667 },
  { w: 768, h: 1024 },
  { w: 1600, h: 900 },
  { w: 1920, h: 1080 },
] as const;

/** Слова настоящего экрана (`components/usage/SsylkiView.tsx`, `lib/usage/admin-view.ts`). */
const HEADING = "Ссылки покупателей";
const LEAD = /Что покупатели делали в турах по ссылкам/;
const FUNNEL_KEYS = ["published", "visited", "viewed", "replaced", "shop"] as const;
const FILTER_LABELS = ["Компания", "Агент", "Период"] as const;
const PERIOD_LABELS = ["7 дней", "30 дней", "90 дней"] as const;

type Usage = {
  ok: true;
  window: { from: string; to: string };
  caption: string;
  summary: { links: number; visits: number };
  funnel: { key: string; n: number }[];
  days: { day: string; visits: number }[];
  partnerOptions: unknown[];
  agentOptions: unknown[];
  table: unknown[];
  tableMore: number;
  truncated: { links: boolean; visits: boolean };
};

function adminPair(): { phone: string; code: string } {
  const pair = process.env.LK_E2E_ADMIN_PAIR ?? "";
  const i = pair.lastIndexOf(":");
  const phone = pair.slice(0, i);
  const code = pair.slice(i + 1);
  if (i < 1 || !/^\d{6}$/.test(code)) {
    throw new Error("s-svodka: не задан LK_E2E_ADMIN_PAIR=<тестовый телефон>:<6 цифр> — тестовый сервер Админа поднимают по шапке файла (ADMIN_PHONES, ADMIN_CODES, TRIAL_OWN_KEY, пустая база)");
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

/** Запрос из страницы (как делает сам экран): браузер шлёт cookie входа, в том числе «Secure» на http://127.0.0.1. Страница уже открыта на нашем адресе. */
async function fetchIn(page: Page, url: string): Promise<{ status: number; body: unknown }> {
  return await page.evaluate(async (u) => {
    const r = await fetch(u, { credentials: "same-origin" });
    let body: unknown = null;
    try {
      body = await r.json();
    } catch {
      body = null;
    }
    return { status: r.status, body };
  }, url);
}

async function openScreen(page: Page, w: number, h: number): Promise<void> {
  await page.setViewportSize({ width: w, height: h });
  const r = await page.goto("/admin/ssylki-pokupatelej", { waitUntil: "networkidle" });
  expect(r?.status(), "страница открылась").toBe(200);
  await expect(page.getByRole("heading", { level: 1, name: HEADING })).toBeVisible();
  // ответ ручки получен: пропала надпись загрузки, подпись «данные на …» появилась
  await expect(page.getByText(/^данные на /)).toBeVisible();
}

const snap = async (page: Page, testInfo: TestInfo, w: number) => {
  const path = testInfo.outputPath(`s-svodka-${w}.png`);
  await page.screenshot({ path, fullPage: true });
  await testInfo.attach(`s-svodka-${w}`, { path, contentType: "image/png" });
};

test.describe("M3 «Ссылки покупателей» · s-svodka (сводка)", () => {
  test.skip(!process.env.LK_E2E_ADMIN_PAIR, "нет LK_E2E_ADMIN_PAIR: тестовый сервер Админа поднимают по шапке файла; пропуск ≠ зелёный");
  test("права: без входа и с чужой cookie ни страницы, ни ручки нет (404), неверный код не пускает, верный — пускает", async ({ browser, baseURL }) => {
    const base = baseURL!;
    const anon = await browser.newContext({ baseURL: base, storageState: { cookies: [], origins: [] } });
    expect((await anon.request.get(`${base}/admin/ssylki-pokupatelej`)).status(), "страница без входа").toBe(404);
    expect((await anon.request.get(`${base}/api/usage/admin`)).status(), "ручка без входа").toBe(404);
    await anon.addCookies([{ name: "lk_admin", value: "9999999999999.podelka.00", url: base }]);
    expect((await anon.request.get(`${base}/admin/ssylki-pokupatelej`)).status(), "страница с чужой cookie").toBe(404);
    expect((await anon.request.get(`${base}/api/usage/admin`)).status(), "ручка с чужой cookie").toBe(404);
    const { phone } = adminPair();
    const bad = await anon.request.post(`${base}/admin/enter`, {
      headers: { "content-type": "application/json", origin: base },
      data: { action: "verify", phone, code: "000000", kind: "perm" },
    });
    expect([401, 429], "неверный код").toContain(bad.status());
    expect((await anon.cookies()).some((c) => c.name === "lk_admin" && c.value.length > 30 && !c.value.includes("podelka"))).toBe(false);
    await anon.close();

    // cookie входа «Secure»: запрос из APIRequestContext по http://127.0.0.1 её не шлёт, браузер — шлёт; поэтому после входа смотрим глазами браузера (страница и fetch из неё)
    const ok = await browser.newContext({ baseURL: base, storageState: { cookies: [], origins: [] } });
    await loginAdmin(ok, base);
    const okPage = await ok.newPage();
    const opened = await okPage.goto(`${base}/admin/ssylki-pokupatelej`);
    expect(opened?.status(), "страница после входа").toBe(200);
    expect((await fetchIn(okPage, "/api/usage/admin")).status, "ручка после входа").toBe(200);
    await ok.close();
  });

  test("данные: ответ ручки — полная форма сводки (пять ступеней воронки по порядку, 14 дней, окно 30 дней), на пустой базе все числа нули; неверные параметры — 400", async ({ context, page, baseURL }) => {
    const base = baseURL!;
    await loginAdmin(context, base);
    await page.goto(`${base}/admin/ssylki-pokupatelej`);
    const r = await fetchIn(page, "/api/usage/admin");
    expect(r.status).toBe(200);
    const u = r.body as Usage;
    expect(u.ok).toBe(true);
    expect(u.funnel.map((s) => s.key), "ступени воронки по порядку").toEqual([...FUNNEL_KEYS]);
    expect(u.days, "визиты по дням — 14 дней").toHaveLength(14);
    expect(u.days.every((d) => /^\d{4}-\d\d-\d\d$/.test(d.day))).toBe(true);
    const span = (Date.parse(u.window.to) - Date.parse(u.window.from)) / 86_400_000;
    expect(Math.round(span), "окно по умолчанию — 30 дней (включая сегодняшний)").toBeGreaterThanOrEqual(29);
    expect(Math.round(span)).toBeLessThanOrEqual(30);
    expect(u.caption.length, "подпись «считаем ссылки и визиты, а не людей»").toBeGreaterThan(10);
    expect(u.truncated).toEqual({ links: false, visits: false });
    // пустая база: ни ссылок, ни визитов, ни строк
    expect(u.summary.links).toBe(0);
    expect(u.summary.visits).toBe(0);
    expect(u.table).toEqual([]);
    expect(u.tableMore).toBe(0);
    expect(u.funnel.every((s) => s.n === 0)).toBe(true);
    expect(u.days.every((d) => d.visits === 0)).toBe(true);
    // лишнее и неверное не принимается (400 с названием ошибки), а не молча подменяется
    for (const [qs, err] of [["test=2", "bad_test"], ["limit=abc", "bad_limit"], ["agent=x", "bad_agent"], ["partner=%D0%BD%D0%B5%20%D1%82%D0%BE", "bad_partner"]] as const) {
      const bad = await fetchIn(page, `/api/usage/admin?${qs}`);
      expect(bad.status, `?${qs}`).toBe(400);
      expect(bad.body, `?${qs}`).toEqual({ error: err });
    }
    // нет такой ссылки — честное «нет», а не пустая карточка
    expect((await fetchIn(page, "/api/usage/admin?job=net-takoj-ssylki-z3320")).status).toBe(404);
  });

  for (const { w, h } of WIDTHS) {
    test(`каркас ${w}: заголовок, подпись, фильтры «Компания · Агент · Период · Считать тестовые», «N ссылок», без горизонтальной прокрутки, кадр`, async ({ context, page, baseURL }, testInfo) => {
      await loginAdmin(context, baseURL!);
      await openScreen(page, w, h);
      await expect(page.getByText(LEAD)).toBeVisible();
      for (const label of FILTER_LABELS) await expect(page.getByRole("combobox", { name: label, exact: true }), `фильтр «${label}»`).toBeVisible();
      await expect(page.getByRole("checkbox", { name: "Считать тестовые" }), "переключатель тестовых").toBeVisible();
      await expect(page.getByRole("combobox", { name: "Агент", exact: true }), "агент недоступен, пока не выбрана компания").toBeDisabled();
      const period = page.getByRole("combobox", { name: "Период", exact: true });
      await expect(period).toHaveValue("30");
      expect(await period.locator("option").allTextContents(), "периоды").toEqual([...PERIOD_LABELS]);
      await expect(page.getByText("0 ссылок", { exact: true }), "счётчик ссылок на пустой базе").toBeVisible();
      await expect(page.getByRole("heading", { name: "Здесь появятся визиты покупателей" }), "заголовок пустого состояния").toBeVisible();
      const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(over, `прокрутка вбок на ширине ${w}`).toBeLessThanOrEqual(0);
      const current = page.locator('[aria-current="page"]').filter({ hasText: HEADING });
      expect(await current.count(), "пункт «Ссылки покупателей» отмечен как текущий").toBeGreaterThan(0);
      await snap(page, testInfo, w);
    });
  }

  test("действие: смена периода и «Считать тестовые» переспрашивают ручку с нужными параметрами, появляется «Сбросить», «Сбросить» возвращает 30 дней", async ({ context, page, baseURL }) => {
    await loginAdmin(context, baseURL!);
    await openScreen(page, 1600, 900);
    const asked: string[] = [];
    page.on("request", (q) => {
      if (q.url().includes("/api/usage/admin?")) asked.push(q.url());
    });
    await expect(page.getByRole("button", { name: "Сбросить", exact: true }), "при фильтрах по умолчанию сбрасывать нечего").toHaveCount(0);
    await page.getByRole("combobox", { name: "Период", exact: true }).selectOption({ label: "7 дней" });
    await expect.poll(() => asked.length, "после смены периода ушёл новый запрос").toBeGreaterThan(0);
    const span7 = (u: string) => {
      const p = new URL(u).searchParams;
      return Math.round((Date.parse(p.get("to")!) - Date.parse(p.get("from")!)) / 86_400_000);
    };
    expect(span7(asked[asked.length - 1]!), "запрос за 7 дней: между краями окна ровно 6 суток (оба края входят)").toBe(6);
    // Z3320 круг 4 (r35, поломка «убрана метка периода в chipsOf» выживала): после смены периода — чип «7 дней» с «×» и «Сбросить», ДО того как включены тестовые
    const chip7 = page.getByRole("button", { name: "Убрать фильтр 7 дней", exact: true });
    await expect(chip7, "чип периода «7 дней» с кнопкой «×»").toBeVisible();
    await expect(page.getByRole("button", { name: "Сбросить", exact: true }), "после смены периода есть что сбросить").toBeVisible();
    await chip7.click();      // «×» у чипа возвращает период по умолчанию и убирает чип
    await expect(page.getByRole("combobox", { name: "Период", exact: true })).toHaveValue("30");
    await expect(chip7).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Сбросить", exact: true }), "фильтры снова по умолчанию — сбрасывать нечего").toHaveCount(0);
    await page.getByRole("combobox", { name: "Период", exact: true }).selectOption({ label: "90 дней" });
    await expect(page.getByRole("button", { name: "Убрать фильтр 90 дней", exact: true }), "чип «90 дней»").toBeVisible();
    await page.getByText("Считать тестовые", { exact: true }).click();   // react-aria прячет сам input — нажимаем на подпись, как человек
    await expect(page.getByRole("checkbox", { name: "Считать тестовые" })).toBeChecked();
    await expect.poll(() => asked.some((u) => new URL(u).searchParams.get("test") === "1"), "запрос с test=1").toBe(true);
    await expect(page.getByRole("button", { name: "Сбросить", exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "Убрать фильтр с тестовыми", exact: true }), "чип «с тестовыми» с кнопкой «×»").toBeVisible();
    await expect(page.getByRole("button", { name: "Убрать фильтр 90 дней", exact: true }), "чип периода остаётся рядом").toBeVisible();
    await page.getByRole("button", { name: "Сбросить", exact: true }).click();
    await expect(page.getByRole("combobox", { name: "Период", exact: true })).toHaveValue("30");
    await expect(page.getByRole("checkbox", { name: "Считать тестовые" })).not.toBeChecked();
    await expect(page.getByRole("button", { name: /^Убрать фильтр/ }), "после «Сбросить» чипов нет").toHaveCount(0);
  });

  test("доступность: у каждой видимой кнопки, ссылки и поля есть название; Tab доходит до фильтра «Период»; на телефоне кнопка меню ≥ 44 px", async ({ context, page, baseURL }) => {
    await loginAdmin(context, baseURL!);
    for (const { w, h } of WIDTHS) {
      await openScreen(page, w, h);
      const nameless = await page.evaluate(() =>
        Array.from(document.querySelectorAll<HTMLElement>("button, a[href], [role=button], input, select"))
          .filter((el) => {
            const r = el.getBoundingClientRect();
            const s = getComputedStyle(el);
            return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none";
          })
          .filter((el) => {
            const labelled = (el as HTMLInputElement).labels?.length ?? 0;
            return !(labelled > 0 || (el.getAttribute("aria-label") ?? "").trim() || (el.innerText ?? "").trim() || (el.getAttribute("title") ?? "").trim());
          })
          .map((el) => el.outerHTML.slice(0, 120)),
      );
      expect(nameless, `кнопки, ссылки и поля без названия на ${w}`).toEqual([]);
      let reached = false;
      for (let i = 0; i < 25 && !reached; i += 1) {
        await page.keyboard.press("Tab");
        reached = await page.getByRole("combobox", { name: "Период", exact: true }).evaluate((el) => el === document.activeElement);
      }
      expect(reached, `Tab на ${w} доходит до «Период»`).toBe(true);
      if (w === 375) {
        const box = await page.getByRole("button", { name: "Открыть меню" }).boundingBox();
        expect(box, "кнопка меню на телефоне").not.toBeNull();
        expect(box!.width).toBeGreaterThanOrEqual(44);
        expect(box!.height).toBeGreaterThanOrEqual(44);
      }
    }
  });

  // Сводка с данными появляется, когда есть опубликованная ссылка покупателя. Её создаёт только настоящая загрузка (пробный путь /try с ключом и публикацией), визиты — настоящий
  // покупатель по ссылке (маячок `components/usage/beacon.js`). На пустой тестовой базе их нет, а создавать их руками или писать в базу напрямую — выдуманные данные (запрещено заданием).
  // Когда на стенде будет настоящая ссылка с визитами, включить проверки ниже.
  test.fixme("сводка с данными: четыре плитки (Визитов · Повторных · Активное время, медиана · Телефон·ПК·планшет, %) с числами из ручки, совпадающими с `summary`", async () => {
    /* причина: нужна опубликованная ссылка с визитами; на пустой базе `modeOf` даёт «пусто впервые», плиток нет */
  });
  test.fixme("воронка: пять ступеней «Опубликовано → Открыли → Смотрели → Меняли мебель → Ушли в магазин», число и «% от прошлой · от опубликованных» текстом, полоса не длиннее предыдущей", async () => {
    /* причина: на пустой базе воронки на экране нет — все ступени нули, экран рисует «пусто впервые» */
  });
  test.fixme("таблица ссылок: колонки Ссылка · Компания · Агент · Опубликована · Визитов · Акт. время · Комнат · Замен · В магазин · Последний визит · Копировали; строка ведёт в `/admin/ssylki-pokupatelej/<номер>`; на телефоне — карточки; IP покупателя нигде не виден", async () => {
    /* причина: нужна хотя бы одна ссылка в базе */
  });
  test.fixme("«Показать 200» при обрезанной таблице, плашки «Данных пока мало» (< 30 ссылок и визитов), «Визитов больше 20 000», «Ссылок больше 5 000»", async () => {
    /* причина: плашки считаются по объёму данных; честно получить их можно только на большой настоящей базе */
  });
});
