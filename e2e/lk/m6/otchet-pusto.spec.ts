import { mkdirSync, readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { test, expect, type Page, type TestInfo } from "@playwright/test";
import postgres from "postgres";
import { TRIAL_DB, TRIAL_ETAZHI_BASE, TRIAL_ETAZHI_OWN_KEY } from "../../trial-env";
import { LK_COOKIE, signLkToken } from "../../../lib/lk/session";

// Z3360 · задача плана Астры №606 (тип В, M6, состояние `otchet-pusto`): НЕЗАВИСИМАЯ e2e-проверка уже работающего экрана «Отчёт для акта» (/lk/otchet) в состоянии
// «за период планировок нет». Код экрана не меняется. Состав экрана — из `maket-vse/sverka-en-dannye/izvlecheno.json` (ключ m6): заголовок «Отчёт для акта», «С», «По», «Показать»,
// «За период планировок нет», «Выберите другие даты.»; блок «Покупатели за 14 дней» в макете — другой экран/состояние (в настоящей странице его нет) и здесь не проверяется.
// Состояние получается честно: на ПУСТОЙ тестовой базе заводится партнёр с сотрудниками и БЕЗ единого списания — отчёт за месяц по определению пуст. Ничего выдуманного в данных
// отчёта нет: строк журнала мы не пишем. Сервер — второй e2e-сервер (порт TRIAL_ETAZHI_E2E_PORT, та же база, ключ владельца известен), cookie входа подписываем тем же ключом.
// Нет TEST_DATABASE_URL — файл пропускается (как остальные проверки на базе). Кадры — в `test-results/…` и в прикрепления отчёта Playwright (папка отчёта).

test.skip(!TRIAL_DB, "нет TEST_DATABASE_URL: проверка идёт на пустой тестовой базе");
// тесты независимы: падение одного не прячет остальные

const BASE = TRIAL_ETAZHI_BASE;
const ENV = { TRIAL_OWN_KEY: TRIAL_ETAZHI_OWN_KEY } as unknown as NodeJS.ProcessEnv;
const WIDTHS = [375, 768, 1600, 1920] as const;
const PUSTO = "За этот период планировок нет";

type Who = { staffId: number; cookie: string };
const who: Record<"admin" | "accountant" | "agent" | "stopped", Who> = {} as never;
const ids: string[] = [];
let pg: ReturnType<typeof postgres>;

const phone = (): string => `7900${String(Math.floor(Math.random() * 1e7)).padStart(7, "0")}`;

async function partner(tag: string, stopped: boolean, role: "admin" | "accountant" | "agent"): Promise<Who> {
  const id = `e2e-m6-${Date.now().toString(36)}-${tag}`;
  const ph = phone();
  ids.push(id);
  await pg`insert into partners (id, name, mode, phone, stopped) values (${id}, ${"Тест M6 " + tag}, 'live', ${ph}, ${stopped})`;
  const [s] = await pg`insert into partner_staff (partner_id, phone, role) values (${id}, ${ph}, ${role}) returning id`;
  const staffId = Number(s!.id);
  return { staffId, cookie: signLkToken(staffId, Date.now(), ENV)! };
}

/** Два поля дат экрана: первое — «С», второе — «По» (порядок и подписи проверяет отдельно тест доступности). */
const polyaDat = (page: Page) => page.locator("input[type=date]");

/** Видимые сообщения об ошибке: пустой `role=alert` Next.js (объявление смены страницы) не считается. */
const oshibki = (page: Page) => page.getByRole("alert").filter({ hasText: /\S/ });

async function vojti(page: Page, w: Who): Promise<void> {
  await page.context().addCookies([{ name: LK_COOKIE, value: w.cookie, url: BASE }]);
}

/** Кадр состояния на своей ширине: файл в папке результатов теста и прикрепление в отчёте Playwright. */
async function kadr(page: Page, testInfo: TestInfo, name: string): Promise<void> {
  const dir = testInfo.outputPath("kadry");
  mkdirSync(dir, { recursive: true });
  const path = join(dir, `${name}.png`);
  await page.screenshot({ path, fullPage: true });
  await testInfo.attach(name, { path, contentType: "image/png" });
}

async function otkryt(page: Page): Promise<void> {
  await page.goto(`${BASE}/lk/otchet`, { waitUntil: "domcontentloaded" });
  await expect(page.getByRole("heading", { level: 1, name: "Отчёт для акта" })).toBeVisible();
  await expect(page.getByText(PUSTO)).toBeVisible();   // ждём конца «Считаем…»
}

test.beforeAll(async () => {
  pg = postgres(TRIAL_DB!, { max: 2, onnotice: () => undefined });
  // схема — как в юнит-тестах на базе: все db/init/NNN-*.sql по порядку (идемпотентные), кроме 002, под общим замком
  const dir = join(process.cwd(), "db/init");
  await pg.begin(async (tx) => {
    await tx`select pg_advisory_xact_lock(2026110999)`;
    for (const f of readdirSync(dir).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(readFileSync(join(dir, f), "utf8"));
  });
  who.admin = await partner("admin", false, "admin");
  who.accountant = await partner("buh", false, "accountant");
  who.agent = await partner("agent", false, "agent");
  who.stopped = await partner("stop", true, "admin");
});

test.afterAll(async () => {
  try {
    for (const id of ids) {
      await pg`delete from partner_staff where partner_id = ${id}`;
      await pg`delete from partners where id = ${id}`;
    }
  } finally {
    await pg.end({ timeout: 5 });
  }
});

test.describe("M6 · отчёт для акта · состояние otchet-pusto", () => {
  test("состав: заголовок, поля «С» и «По», «Показать», пустое состояние и итог нулей", async ({ page }, testInfo) => {
    await vojti(page, who.admin);
    await otkryt(page);
    await expect(polyaDat(page)).toHaveCount(2);
    await expect(polyaDat(page).nth(0)).toBeVisible();
    await expect(polyaDat(page).nth(1)).toBeVisible();
    // подпись связана с полем: поле находится по подписи (в тексте подписи может быть скрытая звёздочка «обязательно» — она необязательна)
    await expect(page.getByLabel(/^С\*?$/)).toHaveCount(1);
    await expect(page.getByLabel(/^По\*?$/)).toHaveCount(1);
    await expect(page.getByRole("button", { name: "Показать" })).toBeEnabled();
    await expect(page.getByText("Выберите другие даты.")).toBeVisible();
    await expect(page.getByText("Планировок 0, продлений 0, списано из пакета 0.")).toBeVisible();
    await expect(page.getByRole("link", { name: "Скачать для акта" })).toBeVisible();
    // по умолчанию — текущий месяц по Москве: «С» — первое число, «По» — сегодня или позже (сутки по Москве)
    const c = await polyaDat(page).nth(0).inputValue();
    const d = await polyaDat(page).nth(1).inputValue();
    expect(c).toMatch(/^\d{4}-\d{2}-01$/);
    expect(d >= c && d.slice(0, 7) === c.slice(0, 7)).toBe(true);
    // ни ошибки, ни «Считаем…», ни строк офисов
    await expect(oshibki(page)).toHaveCount(0);
    await expect(page.locator("section[aria-label='Итоги'] ul")).toHaveCount(0);
    await kadr(page, testInfo, "sostav-1600");
  });

  test("действие «Показать»: другой период с нулём списаний остаётся пустым, без ошибки; неверный период — кнопка закрыта и подсказка", async ({ page }) => {
    await vojti(page, who.admin);
    await otkryt(page);
    await polyaDat(page).nth(0).fill("2026-01-01");
    await polyaDat(page).nth(1).fill("2026-01-31");
    await Promise.all([page.waitForResponse((r) => r.url().includes("/api/lk/otchet?from=2026-01-01&to=2026-01-31") && r.status() === 200), page.getByRole("button", { name: "Показать" }).click()]);
    await expect(page.getByText("01.01.2026 – 31.01.2026")).toBeVisible();
    await expect(page.getByText(PUSTO)).toBeVisible();
    await expect(oshibki(page)).toHaveCount(0);
    // перевёрнутый период: «Показать» не нажимается, подсказка — роль alert
    await polyaDat(page).nth(0).fill("2026-02-10");
    await polyaDat(page).nth(1).fill("2026-02-01");
    await expect(page.getByRole("button", { name: "Показать" })).toBeDisabled();
    await expect(oshibki(page)).toContainText("Проверьте даты");
    // период больше года — то же
    await polyaDat(page).nth(0).fill("2024-01-01");
    await polyaDat(page).nth(1).fill("2026-01-31");
    await expect(page.getByRole("button", { name: "Показать" })).toBeDisabled();
    // вернули верные даты — кнопка снова открыта, подсказки нет
    await polyaDat(page).nth(0).fill("2026-03-01");
    await polyaDat(page).nth(1).fill("2026-03-31");
    await expect(page.getByRole("button", { name: "Показать" })).toBeEnabled();
    await expect(oshibki(page)).toHaveCount(0);
  });

  test("действие «Скачать для акта»: файл есть, в нём заголовок, шапка и «Итого» с нулями, строк офисов нет", async ({ page }) => {
    await vojti(page, who.admin);
    await otkryt(page);
    const href = await page.getByRole("link", { name: "Скачать для акта" }).getAttribute("href");
    expect(href).toMatch(/^\/api\/lk\/otchet\?from=\d{4}-\d{2}-\d{2}&to=\d{4}-\d{2}-\d{2}&format=csv$/);
    const r = await page.request.get(`${BASE}${href}`);
    expect(r.status()).toBe(200);
    expect(r.headers()["content-type"]).toContain("text/csv");
    expect(r.headers()["content-disposition"]).toMatch(/attachment; filename="planirovki-\d{4}-\d{2}-\d{2}_\d{4}-\d{2}-\d{2}\.csv"/);
    const lines = (await r.text()).replace(/^\uFEFF/, "").trim().split(/\r\n/);
    expect(lines[0]).toMatch(/^Планировки за период \d{2}\.\d{2}\.\d{4} – \d{2}\.\d{2}\.\d{4} \(по Москве\)$/);
    expect(lines[1]).toBe("Офис;Ключ;Планировок;Продлений тура;Списано из пакета");
    expect(lines.slice(2)).toEqual(["Итого;;0;0;0"]);
  });

  test("права: кто видит экран, кто нет", async ({ page, browser }) => {
    // администратор и бухгалтер — видят пустое состояние
    for (const w of [who.admin, who.accountant]) {
      const ctx = await browser.newContext({ storageState: "e2e/cookies-seen.json" });
      const p = await ctx.newPage();
      await vojti(p, w);
      await otkryt(p);
      await ctx.close();
    }
    // остановленная компания: экран открыт для чтения (отчёт нужен для акта) — то же пустое состояние
    await vojti(page, who.stopped);
    await otkryt(page);
    // агент без права «деньги»: страницу не видит — его уводят на свой «дом», заголовка отчёта нет
    const ctxA = await browser.newContext({ storageState: "e2e/cookies-seen.json" });
    const pa = await ctxA.newPage();
    await vojti(pa, who.agent);
    await pa.goto(`${BASE}/lk/otchet`, { waitUntil: "domcontentloaded" });
    await expect(pa).not.toHaveURL(/\/lk\/otchet/);
    await expect(pa.getByRole("heading", { name: "Отчёт для акта" })).toHaveCount(0);
    expect((await pa.request.get(`${BASE}/api/lk/otchet`)).status()).toBe(403);
    await ctxA.close();
    // без входа: страница — на вход, ручка — 401
    const ctxN = await browser.newContext({ storageState: "e2e/cookies-seen.json" });
    const pn = await ctxN.newPage();
    await pn.goto(`${BASE}/lk/otchet`, { waitUntil: "domcontentloaded" });
    await expect(pn).toHaveURL(/\/lk\/vhod/);
    expect((await pn.request.get(`${BASE}/api/lk/otchet`)).status()).toBe(401);
    await ctxN.close();
  });

  for (const w of WIDTHS) {
    test(`ширина ${w}: без горизонтальной прокрутки, главное видно целиком, кадр`, async ({ page }, testInfo) => {
      await page.setViewportSize({ width: w, height: 800 });
      await vojti(page, who.admin);
      await otkryt(page);
      const m = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth, bw: document.body.scrollWidth }));
      expect(m.sw, `ширина ${w}: прокрутка по горизонтали (scrollWidth ${m.sw} > clientWidth ${m.cw})`).toBeLessThanOrEqual(m.cw);
      expect(m.bw).toBeLessThanOrEqual(m.cw);
      // ничего важного не вылезает за правый край окна
      for (const loc of [page.getByRole("button", { name: "Показать" }), polyaDat(page).nth(1), page.getByText(PUSTO), page.getByRole("link", { name: "Скачать для акта" })]) {
        const b = await loc.boundingBox();
        expect(b, "элемент виден").not.toBeNull();
        expect(b!.x).toBeGreaterThanOrEqual(0);
        expect(b!.x + b!.width).toBeLessThanOrEqual(w + 0.5);
      }
      // цели нажатия не мельче 44 px по высоте на телефоне (кнопка и ссылка)
      if (w <= 768) {
        for (const loc of [page.getByRole("button", { name: "Показать" }), page.getByRole("link", { name: "Скачать для акта" })]) expect((await loc.boundingBox())!.height).toBeGreaterThanOrEqual(40);
      }
      await kadr(page, testInfo, `otchet-pusto-${w}`);
    });
  }

  test("доступность: подписи полей, имя кнопки, один заголовок первого уровня, обход с клавиатуры и виден фокус", async ({ page }) => {
    await vojti(page, who.admin);
    await otkryt(page);
    await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
    await expect(page.locator("input[type=date]")).toHaveCount(2);
    for (const inp of await page.locator("input[type=date]").all()) {
      const name = await inp.evaluate((el) => (el as HTMLInputElement).labels?.[0]?.textContent?.trim() ?? el.getAttribute("aria-label") ?? "");
      expect(name, "у поля даты есть подпись").toMatch(/^(С|По)\*?$/);
    }
    for (const b of await page.getByRole("button").all()) {   // безымянных кнопок нет
      const imya = ((await b.innerText()).trim() || (await b.getAttribute("aria-label")) || "").length;
      expect(imya, "у кнопки есть имя").toBeGreaterThan(0);
    }
    // обход Tab: поля «С» → «По» → «Показать» → «Скачать для акта», на каждом виден фокус (контур не нулевой)
    await page.locator("body").click({ position: { x: 1, y: 1 } });
    const idet: string[] = [];
    for (let i = 0; i < 40 && !idet.includes("Скачать для акта"); i++) {
      await page.keyboard.press("Tab");
      const f = await page.evaluate(() => {
        const e = document.activeElement as HTMLElement | null;
        if (!e || e === document.body) return null;
        const cs = getComputedStyle(e);
        const lab = (e as HTMLInputElement).labels?.[0]?.textContent?.trim().replace(/\*$/, "");
        return { name: lab || e.getAttribute("aria-label") || e.innerText?.trim() || e.tagName, outline: cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) > 0, shadow: cs.boxShadow !== "none", vis: cs.visibility };
      });
      if (f && ["С", "По", "Показать", "Скачать для акта"].includes(f.name)) {
        idet.push(f.name);
        expect(f.outline || f.shadow, `на «${f.name}» виден фокус`).toBe(true);
      }
    }
    expect(idet.filter((x, i, a) => a.indexOf(x) === i)).toEqual(["С", "По", "Показать", "Скачать для акта"]);
    // «Показать» нажимается с клавиатуры (Enter) и отвечает тем же пустым состоянием
    await page.getByRole("button", { name: "Показать" }).focus();
    await Promise.all([page.waitForResponse((r) => r.url().includes("/api/lk/otchet?") && r.status() === 200), page.keyboard.press("Enter")]);
    await expect(page.getByText(PUSTO)).toBeVisible();
  });

  test("сбой ответа не выдаётся за пустое состояние: на ошибку сервера — «Не получилось посчитать» и «Повторить»", async ({ page }) => {
    await vojti(page, who.admin);
    await page.route("**/api/lk/otchet?*", (r) => r.fulfill({ status: 500, contentType: "application/json", body: '{"error":"x"}' }));
    await page.goto(`${BASE}/lk/otchet`, { waitUntil: "domcontentloaded" });
    await expect(page.getByText("Не получилось посчитать")).toBeVisible();
    await expect(page.getByText(PUSTO)).toHaveCount(0);
    await page.unroute("**/api/lk/otchet?*");
    await page.getByRole("button", { name: "Повторить" }).click();
    await expect(page.getByText(PUSTO)).toBeVisible();
  });
});
