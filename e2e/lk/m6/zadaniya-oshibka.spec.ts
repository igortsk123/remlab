import { promises as fs } from "node:fs";
import path from "node:path";
import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";
import postgres from "postgres";
import { LK_COOKIE, signLkToken } from "@/lib/lk/session";
import { ADMIN_COOKIE, signAdminToken } from "@/lib/admin/session";
import { TRIAL_DB, TRIAL_ETAZHI_BASE, TRIAL_ETAZHI_OWN_KEY } from "../../trial-env";

// Z3356 (план Астры № 600, тип В, M6, состояние zadaniya-oshibka): кабинет партнёра → «Задания», список не загрузился.
// Независимая проверка уже работающего экрана `components/lk/PlansView.tsx` (страница `/lk/zadaniya`, ручка `/api/lk/plans`): код экрана не менялся.
// Состояние получается без выдуманных данных: запрос списка из браузера перехватывается (`page.route`) и получает сбой — 500 или обрыв соединения; заданий в ответе нет вообще.
// Для «Повторить» связь «возвращается» — запрос идёт в настоящую ручку тестовой базы, и партнёр без заданий видит «Заданий пока нет» (ни одной придуманной строки).
// Партнёр нужен только для входа (страница при входе ходит в базу): в тестовой базе заводится один партнёр `e2e-zd-…` с пакетом 10, двумя сотрудниками (рабочий и выключенный),
// после прогона всё это удаляется. Рабочая база и стенд не трогаются. Cookie кабинета подписывается тем же кодом, что на сервере (ключ владельца теста известен).
// Свой сервер — тот же, что у e2e/trial-etazhi.spec.ts (порт 3002); без TEST_DATABASE_URL — пропуск, как у остальных проверок на базе.
// Кадры на каждую ширину — в папку отчёта Playwright (`test-results/…/zadaniya-oshibka-<ширина>.png`, они же вложены в отчёт).
// Запуск: bash ~/remlab-logs/na-azure pnpm exec playwright test e2e/lk/m6/zadaniya-oshibka.spec.ts (на cpu1 нет базы и сборки → «пропущено»/не стартует; настоящий прогон — CI-job e2e).
//
// Расхождения с макетом (в сдаче; макет — izvlecheno.json → m6.states["zadaniya-oshibka"]): макет — «Не получилось загрузить.» / «Планировки не пропали.» и кнопка «＋ Загрузить планировку» в шапке;
// экран — «Не получилось загрузить задания» / «Проверьте соединение и попробуйте ещё раз.», кнопки «Загрузить планировку» при ошибке нет (она появляется после первой загрузки списка, PlansView.tsx:123).
// Проверка держится за экран (код не менять), тексты — в константах; отсутствие кнопки проверено и подписано как известное расхождение.
test.skip(!TRIAL_DB, "нужна TEST_DATABASE_URL");

const BASE = TRIAL_ETAZHI_BASE;
const OWN_ENV: NodeJS.ProcessEnv = { ...process.env, TRIAL_OWN_KEY: TRIAL_ETAZHI_OWN_KEY };
const WIDTHS = [375, 768, 1600, 1920] as const;
const PATH = "/lk/zadaniya";
const PLANS = "**/api/lk/plans*";
const T_ZAGOLOVOK = "Не получилось загрузить задания";
const T_PODSKAZKA = "Проверьте соединение и попробуйте ещё раз.";
const T_PUSTO = "Заданий пока нет";
const ID = `e2e-zd-${Date.now().toString(36)}`;

let pg: ReturnType<typeof postgres>;
let rabochij = 0;
let vyklyuchen = 0;

test.beforeAll(async () => {
  pg = postgres(TRIAL_DB!, { max: 2, onnotice: () => undefined });
  const dir = path.join(process.cwd(), "db/init");
  await pg.begin(async (tx) => {
    await tx`select pg_advisory_xact_lock(2026110999)`;
    for (const f of (await fs.readdir(dir)).filter((n) => /^\d{3}-.*\.sql$/.test(n)).sort()) await tx.unsafe(await fs.readFile(path.join(dir, f), "utf8"));
  });
  await pg`insert into partners (id, name, mode, email) values (${ID}, ${`Проверка ${ID}`}, 'test', ${`${ID}@zd-e2e.example`})`;
  await pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${ID}, 'test', 10)`;
  const [a] = await pg`insert into partner_staff (partner_id, email, role) values (${ID}, ${`${ID}-rabochij@zd-e2e.example`}, 'admin') returning id`;
  const [b] = await pg`insert into partner_staff (partner_id, email, role, active) values (${ID}, ${`${ID}-vyklyuchen@zd-e2e.example`}, 'accountant', false) returning id`;
  rabochij = Number(a!.id);
  vyklyuchen = Number(b!.id);
});
test.afterAll(async () => {
  if (!pg) return;
  await pg`delete from partner_staff where partner_id = ${ID}`;
  await pg`delete from partner_limit_ledger where partner_id = ${ID}`;
  await pg`delete from partners where id = ${ID}`;
  await pg.end();
});

const cookieOf = (staffId: number): string => {
  const v = signLkToken(staffId, Date.now(), OWN_ENV);
  if (!v) throw new Error("ключ владельца теста короче 32 знаков — cookie не подписать");
  return v;
};
const vojti = async (browser: Browser, width = 1600, height = 900): Promise<{ ctx: BrowserContext; page: Page }> => {
  const ctx = await browser.newContext({ storageState: "e2e/cookies-seen.json", viewport: { width, height } });
  await ctx.addCookies([{ name: LK_COOKIE, value: cookieOf(rabochij), url: BASE }]);
  return { ctx, page: await ctx.newPage() };
};
const okno = (page: Page) => ({
  zagolovok: page.getByRole("heading", { level: 1, name: "Задания" }),
  signal: page.getByRole("alert").filter({ hasText: T_ZAGOLOVOK }),
  povtorit: page.getByRole("button", { name: "Повторить" }),
  zagruzit: page.getByRole("button", { name: "Загрузить планировку" }),
});
/** Все запросы списка отвечают сбоем; счётчик — сколько раз экран спросил. */
const slomat = async (page: Page, kak: "500" | "obryv"): Promise<{ n: () => number }> => {
  let n = 0;
  await page.route(PLANS, async (route) => {
    n += 1;
    if (kak === "obryv") await route.abort("failed");
    else await route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ error: "server" }) });
  });
  return { n: () => n };
};
const bezGorizontalnojProkrutki = async (page: Page): Promise<void> => {
  const r = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }));
  expect(r.sw, `горизонтальная прокрутка: ширина страницы ${r.sw} > окна ${r.cw}`).toBeLessThanOrEqual(r.cw + 1);
};

test.describe("M6 · кабинет партнёра · «Задания» · «Не получилось загрузить» (zadaniya-oshibka)", () => {
  test("права: без входа, с выключенным сотрудником и с чужим cookie список недоступен (вход / 401); вошедший партнёр видит экран", async ({ browser, request }) => {
    const ctx = await browser.newContext({ storageState: "e2e/cookies-seen.json" });
    const p = await ctx.newPage();
    await p.goto(BASE + PATH);
    expect(new URL(p.url()).pathname, "без входа страница ведёт на вход").toBe("/lk/vhod");
    await expect(p.getByText(T_ZAGOLOVOK)).toHaveCount(0);
    await ctx.close();
    expect((await request.get(`${BASE}/api/lk/plans`)).status(), "без входа ручка").toBe(401);
    expect((await request.get(`${BASE}/api/lk/plans`, { headers: { cookie: `${LK_COOKIE}=${cookieOf(vyklyuchen)}` } })).status(), "сотрудник выключен — как не вошёл").toBe(401);
    const celyj = cookieOf(rabochij);
    const isporchen = celyj.slice(0, -1) + (celyj.endsWith("0") ? "1" : "0");
    expect((await request.get(`${BASE}/api/lk/plans`, { headers: { cookie: `${LK_COOKIE}=${isporchen}` } })).status(), "подпись испорчена").toBe(401);
    const vladelec = signAdminToken(Date.now(), OWN_ENV);
    expect(vladelec, "ключ владельца теста").toBeTruthy();
    expect((await request.get(`${BASE}/api/lk/plans`, { headers: { cookie: `${ADMIN_COOKIE}=${vladelec}` } })).status(), "cookie владельца партнёру не подходит").toBe(401);
    const v = await vojti(browser);
    await v.page.goto(BASE + PATH);
    expect(new URL(v.page.url()).pathname, "вошедший остаётся на «Заданиях»").toBe(PATH);
    await expect(okno(v.page).zagolovok).toBeVisible();
    expect((await v.ctx.request.get(`${BASE}/api/lk/plans`)).status(), "вошедший: ручка").toBe(200);
    await v.ctx.close();
  });

  test("состояние: ручка ответила 500 → сообщение об ошибке и «Повторить», ни строки списка, ни «Заданий пока нет»; заголовок экрана остался", async ({ browser }) => {
    const { ctx, page } = await vojti(browser);
    const s = await slomat(page, "500");
    await page.goto(BASE + PATH);
    const o = okno(page);
    await expect(o.zagolovok).toBeVisible();
    await expect(o.signal).toBeVisible();
    await expect(o.signal.getByText(T_PODSKAZKA)).toBeVisible();
    await expect(o.povtorit).toBeVisible();
    await expect(page.getByRole("table")).toHaveCount(0);                                // строк списка нет
    await expect(page.getByText(T_PUSTO)).toHaveCount(0);                                // ошибка не выдаётся за «заданий нет»
    await expect(page.getByText("Ничего не найдено")).toHaveCount(0);
    expect(s.n(), "экран спросил список хотя бы раз").toBeGreaterThanOrEqual(1);
    await ctx.close();
  });

  test("известное расхождение с макетом: при ошибке кнопки «Загрузить планировку» нет (появляется после первой загрузки списка)", async ({ browser }) => {
    const { ctx, page } = await vojti(browser);
    await slomat(page, "500");
    await page.goto(BASE + PATH);
    const o = okno(page);
    await expect(o.signal).toBeVisible();
    await expect(o.zagruzit).toHaveCount(0);   // в макете «＋ Загрузить планировку» стоит в шапке и при ошибке
    await ctx.close();
  });

  // Макет (izvlecheno.json → m6.states["zadaniya-oshibka"], как записала p18; файла макета в репозитории нет, r22 его не сверяла): «Не получилось загрузить.», «Планировки не пропали.»
  // и кнопка «＋ Загрузить планировку» в шапке даже при ошибке. Экран (PlansView.tsx:123, 138-147) показывает «Не получилось загрузить задания» / «Проверьте соединение и попробуйте ещё раз.»
  // и кнопки при ошибке не рисует. Код экрана в этой задаче не меняется — расхождение оформлено как fixme; решение (менять экран или макет) — за дизайном/директором.
  test.fixme("расхождение с макетом: при ошибке — тексты «Не получилось загрузить.» / «Планировки не пропали.» и кнопка «Загрузить планировку» в шапке", async ({ browser }) => {
    const { ctx, page } = await vojti(browser);
    await slomat(page, "500");
    await page.goto(BASE + PATH);
    await expect(page.getByText("Не получилось загрузить.", { exact: true })).toBeVisible();
    await expect(page.getByText("Планировки не пропали.", { exact: true })).toBeVisible();
    await expect(okno(page).zagruzit).toBeVisible();
    await ctx.close();
  });

  test("сессия кончилась при открытой странице: список ответил 401 → экран уводит на вход, а не показывает «Не получилось загрузить»", async ({ browser }) => {
    const { ctx, page } = await vojti(browser);
    await page.route(PLANS, (route) => route.fulfill({ status: 401, contentType: "application/json", body: JSON.stringify({ error: "unauthorized" }) }));
    // вошедшего со страницы входа могут вернуть назад — ловим сам запрос на /lk/vhod, а не конечный адрес
    const naVhod = page.waitForRequest((r) => new URL(r.url()).pathname === "/lk/vhod", { timeout: 15_000 });
    await page.goto(BASE + PATH).catch(() => undefined);
    await naVhod;
    await ctx.close();
  });

  test("состояние: обрыв соединения (запрос не дошёл) выглядит так же, как 500", async ({ browser }) => {
    const { ctx, page } = await vojti(browser);
    await slomat(page, "obryv");
    await page.goto(BASE + PATH);
    const o = okno(page);
    await expect(o.signal).toBeVisible();
    await expect(o.povtorit).toBeVisible();
    await ctx.close();
  });

  test("действие: «Повторить» спрашивает список снова; пока сбой — ошибка остаётся; вернулась связь — ошибка уходит, вместо неё «Заданий пока нет» из настоящей ручки", async ({ browser }) => {
    const { ctx, page } = await vojti(browser);
    const s = await slomat(page, "500");
    await page.goto(BASE + PATH);
    const o = okno(page);
    await expect(o.signal).toBeVisible();
    const pered = s.n();
    await o.povtorit.click();
    await expect.poll(() => s.n(), "«Повторить» не сделала нового запроса").toBeGreaterThan(pered);
    await expect(o.signal).toBeVisible();                                                // сбой тот же — ошибка на месте, экран не завис
    await expect(o.povtorit).toBeVisible();
    await page.unroute(PLANS);                                                           // связь вернулась: дальше запрос идёт в настоящую ручку тестовой базы
    await o.povtorit.click();
    await expect(o.signal).toHaveCount(0);
    await expect(page.getByRole("heading", { level: 2, name: T_PUSTO })).toBeVisible();
    await expect(o.zagruzit).toBeVisible();                                              // после успешной загрузки кнопка «Загрузить планировку» появилась
    await ctx.close();
  });

  test("доступность: ошибка объявлена (role=alert), «Повторить» имеет имя, достаётся Tab-ом, фокус виден, Enter повторяет запрос", async ({ browser }) => {
    const { ctx, page } = await vojti(browser);
    const s = await slomat(page, "500");
    await page.goto(BASE + PATH);
    const o = okno(page);
    await expect(o.signal).toBeVisible();
    await expect(o.povtorit).toHaveAccessibleName("Повторить");
    await expect(o.zagolovok).toHaveCount(1);
    await page.locator("body").click({ position: { x: 1, y: 1 } });
    let dostali = false;
    for (let i = 0; i < 25 && !dostali; i += 1) {                                        // в кабинете перед кнопкой меню и шапка — Tab-ов больше, чем на одной странице
      await page.keyboard.press("Tab");
      dostali = await o.povtorit.evaluate((el) => el === document.activeElement);
    }
    expect(dostali, "кнопка «Повторить» не достаётся Tab-ом за 25 нажатий").toBe(true);
    const kontur = await o.povtorit.evaluate((el) => {
      const st = getComputedStyle(el);
      return st.boxShadow !== "none" || (st.outlineStyle !== "none" && parseFloat(st.outlineWidth) > 0);
    });
    expect(kontur, "у кнопки в фокусе нет видимого контура").toBe(true);
    const ranshe = s.n();
    await page.keyboard.press("Enter");
    await expect.poll(() => s.n(), "Enter на «Повторить» не повторил запрос").toBeGreaterThan(ranshe);
    await ctx.close();
  });

  for (const w of WIDTHS) {
    test(`ширина ${w}: ошибка видна целиком, без горизонтальной прокрутки, «Повторить» внутри окна; кадр`, async ({ browser }, testInfo) => {
      const { ctx, page } = await vojti(browser, w, w < 768 ? 667 : 900);
      await slomat(page, "500");
      await page.goto(BASE + PATH);
      const o = okno(page);
      await expect(o.signal).toBeVisible();
      await expect(o.povtorit).toBeVisible();
      await bezGorizontalnojProkrutki(page);
      const kn = (await o.povtorit.boundingBox())!;
      const okn = page.viewportSize()!;
      expect(kn.x, "кнопка левее окна").toBeGreaterThanOrEqual(0);
      expect(kn.x + kn.width, "кнопка правее окна").toBeLessThanOrEqual(okn.width + 1);
      const put = testInfo.outputPath(`zadaniya-oshibka-${w}.png`);
      await page.screenshot({ path: put, fullPage: true });
      await testInfo.attach(`zadaniya-oshibka-${w}`, { path: put, contentType: "image/png" });
      await ctx.close();
    });
  }
});
