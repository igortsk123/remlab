import { test, expect, type Page, type TestInfo } from "@playwright/test";
import postgres from "postgres";
import { signLkToken } from "../../../lib/lk/session";
import { D_SPISOK_MAKET, stranicaPoMaketu } from "../../../tests/unit/fixtures/lk/m7/d-spisok";

// Z4240 (план Астры №629, тип Б): «Инструкция для программиста» (M7, состояние d-spisok) в НАСТОЯЩЕМ кабинете — /lk/dokumentaciya, настоящие данные из базы.
// Что здесь настоящее: партнёры, сотрудники и ключи лежат в тестовой БД (схема db/init), плашка над «Примерами кода» строится по списку ключей этого партнёра
// (lib/lk/primery-vhod.ts → lib/lk/keys.ts), «Создать ключ» настоящим запросом /api/lk/keys пишет ключ в БД. Подставных чисел нет; второго экрана нет.
// Что сверяется с макетом: оглавление (16 разделов, слова макета с четырьмя известными расхождениями из фикстуры Z3130 — D_SPISOK_RASHOZHDENIYA), пять языков,
// четыре шага, три вида плашки ключа. Код страницы менялся только выносом решения про ключи в чистую функцию (поведение прежнее).
//
// Состояние в БД засевает сама спека (beforeAll по TEST_DATABASE_URL, в afterAll убирает; имена условные, настоящих людей и ключей нет), скрипта-засевщика рядом нет:
//   партнёр «e2e-doc-klyuch»: админ, бухгалтер, агент с API, агент без API; один действующий ключ сайта (scopes {api}) → «ключ есть»;
//   партнёр «e2e-doc-bez»: админ; есть ТОЛЬКО отозванный ключ и служебный «Проверка подключения» (scopes {api,proverka}) → «ключа нет»;
//   партнёр «e2e-doc-stop»: остановлен, админ.
// Номера сотрудников берутся из базы при засеве (bigserial), вручную их задавать не нужно.
// Нужны: своя пустая тестовая база со схемой db/init (TEST_DATABASE_URL) и свой сервер на ней — порт E2E_PORT, DATABASE_URL = та же база, TRIAL_OWN_KEY (≥ 32 знаков);
// тот же ключ — в E2E_LK_KEY (подпись cookie `lk_partner`, lib/lk/session.ts). Нет E2E_LK_KEY или TEST_DATABASE_URL — файл пропускается (общий прогон CI не страдает).
// Запуск — только на cpu1 (REMLAB_OKNO=p13 bash ~/remlab-logs/na-azure …). «Создать ключ» пишет ключ в тестовую базу — базу пересоздавать на каждый запуск.

const KEY = process.env.E2E_LK_KEY ?? "";
const DB = process.env.TEST_DATABASE_URL ?? "";
const STAFF = { klyuch: 0, bez: 0, buh: 0, agent: 0, agentNo: 0, stop: 0 };
const PARTNERY = ["e2e-doc-klyuch", "e2e-doc-bez", "e2e-doc-stop"];
let pg: ReturnType<typeof postgres> | null = null;

/** Засев: партнёры, сотрудники, ключи. Повторный запуск на той же базе безопасен (upsert; ключи этих партнёров пересоздаются). */
async function zasev(sql: ReturnType<typeof postgres>): Promise<void> {
  await sql`delete from partner_keys where partner_id = any(${PARTNERY})`;
  await sql`insert into partners (id, name, contract_no, contract_date) values
    ('e2e-doc-klyuch', 'ООО «Мебель-Юг» (условно)', 'E2E-1', '2026-12-01'), ('e2e-doc-bez', 'ООО «Без ключа» (условно)', 'E2E-2', '2026-12-01')
    on conflict (id) do update set stopped = false`;
  await sql`insert into partners (id, name, stopped) values ('e2e-doc-stop', 'ООО «Остановлено» (условно)', true) on conflict (id) do update set stopped = true`;
  const staff = async (partner: string, email: string, role: string, canApi: boolean): Promise<number> => {
    const [r] = await sql<{ id: string }[]>`insert into partner_staff (partner_id, email, role, can_api) values (${partner}, ${email}, ${role}, ${canApi})
      on conflict (email) do update set partner_id = excluded.partner_id, role = excluded.role, can_api = excluded.can_api, active = true returning id`;
    if (!r) throw new Error(`засев: сотрудник ${email} не записан`);
    return Number(r.id);
  };
  STAFF.klyuch = await staff("e2e-doc-klyuch", "anna@e2e-doc.example.test", "admin", false);
  STAFF.buh = await staff("e2e-doc-klyuch", "vera@e2e-doc.example.test", "accountant", false);
  STAFF.agent = await staff("e2e-doc-klyuch", "agent@e2e-doc.example.test", "agent", true);
  STAFF.agentNo = await staff("e2e-doc-klyuch", "agent2@e2e-doc.example.test", "agent", false);
  STAFF.bez = await staff("e2e-doc-bez", "boris@e2e-doc.example.test", "admin", false);
  STAFF.stop = await staff("e2e-doc-stop", "gleb@e2e-doc.example.test", "admin", false);
  await sql`insert into partner_keys (key_hash, partner_id, label, active, scopes, hint) values
    (repeat('a', 64), 'e2e-doc-klyuch', 'Сайт', true, '{api}', 'rl_test_e2eA…WXYZ'),
    (repeat('b', 64), 'e2e-doc-bez', 'Старый', false, '{api}', 'rl_test_e2eB…OLD1'),
    (repeat('c', 64), 'e2e-doc-bez', 'Проверка подключения', true, '{api,proverka}', 'rl_test_e2eC…SERV')`;
}

/** Уборка: что можно — удаляем; зависимые записи других таблиц (журнал, сессии) не трогаем — база одноразовая, повторный засев идемпотентен. */
async function uborka(sql: ReturnType<typeof postgres>): Promise<void> {
  try {
    await sql`delete from partner_keys where partner_id = any(${PARTNERY})`;
    await sql`delete from partner_staff where partner_id = any(${PARTNERY})`;
    await sql`delete from partners where id = any(${PARTNERY})`;
  } catch {
    // есть зависимые записи — оставляем
  }
}

const SHIRINY = [375, 768, 1600, 1920] as const;
const URL_DOC = "/lk/dokumentaciya";
const RAZDELY = stranicaPoMaketu(D_SPISOK_MAKET).razdely;

test.skip(KEY.length < 32 || !DB, "нет E2E_LK_KEY или TEST_DATABASE_URL: нужен свой сервер на тестовой базе (см. шапку файла)");

test.beforeAll(async () => {
  pg = postgres(DB, { max: 1, onnotice: () => undefined });
  await zasev(pg);
});
test.afterAll(async () => {
  if (pg) { await uborka(pg); await pg.end({ timeout: 5 }); }
});

function kuka(staffId: number) {
  const token = signLkToken(staffId, Date.now(), { TRIAL_OWN_KEY: KEY } as unknown as NodeJS.ProcessEnv);
  expect(token, "cookie кабинета подписана").not.toBeNull();
  return token!;
}

async function voiti(page: Page, staffId: number) {
  expect(staffId, "сотрудник засеян в базе").toBeGreaterThan(0);
  const origin = `http://127.0.0.1:${process.env.E2E_PORT ?? 3000}`;
  await page.context().addCookies([{ name: "lk_partner", value: kuka(staffId), url: origin }]);
}

async function otkryt(page: Page, url = URL_DOC) {
  const r = await page.goto(url, { waitUntil: "networkidle" });
  expect(r?.status(), `${url} отвечает 200`).toBe(200);
  await expect(page.getByRole("heading", { level: 1, name: "Инструкция для программиста" })).toBeVisible();
}

const plashka = (page: Page) => page.locator("section[aria-label='Примеры кода']").locator("div.rounded-lg").first();

async function kadr(page: Page, testInfo: TestInfo, imya: string, shirina: number) {
  await page.waitForTimeout(400);
  const put = testInfo.outputPath(`m7-d-spisok-${imya}-${shirina}.png`);
  await page.screenshot({ path: put, fullPage: true });
  await testInfo.attach(`m7-d-spisok-${imya}-${shirina}`, { path: put, contentType: "image/png" });
}

async function bezGorizontalnojProkrutki(page: Page) {
  const w = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, inner: window.innerWidth }));
  expect(w.scroll, "нет горизонтальной прокрутки страницы").toBeLessThanOrEqual(w.inner + 1);
}

test.describe("Кабинет · Инструкция для программиста · список (m7, d-spisok): ключ есть", () => {
  test("содержимое: заголовок, открытая ссылка для программиста, оглавление из 16 разделов, «Примеры кода», плашка «ВАШ_КЛЮЧ → ваш ключ» и «Ключи →»", async ({ page }) => {
    await page.setViewportSize({ width: 1600, height: 1000 });
    await voiti(page, STAFF.klyuch);
    await otkryt(page);
    await expect(page.getByText(/Ссылка без входа, для вашего программиста:/)).toBeVisible();
    await expect(page.getByRole("link", { name: /\/partner\/api$/ })).toHaveAttribute("href", "/partner/api");
    const toc = page.getByRole("navigation", { name: "Разделы документации" });
    await expect(toc.getByRole("link")).toHaveCount(RAZDELY.length);
    expect(RAZDELY).toHaveLength(16);
    for (const r of RAZDELY) await expect(toc.getByRole("link", { name: r, exact: true }), `раздел «${r}» в оглавлении`).toBeVisible();
    // «Примеры кода» — сразу после «Быстрого старта», как в макете
    expect(RAZDELY.indexOf("Примеры кода")).toBe(RAZDELY.indexOf("Быстрый старт") + 1);
    const p = plashka(page);
    await expect(p.locator("mark")).toHaveText("ВАШ_КЛЮЧ");
    await expect(p).toContainText("→ ваш ключ");
    await expect(p.getByRole("link", { name: "Ключи →" })).toHaveAttribute("href", "/lk/klyuchi");
    await expect(p.getByRole("button", { name: "Создать ключ" })).toHaveCount(0);
    await expect(p).not.toContainText("Ключа нет");
  });

  test("языки и шаги: пять вкладок, по умолчанию cURL; четыре шага со своими подписями, выбранный — aria-current; смена языка меняет файл и запуск", async ({ page }) => {
    await page.setViewportSize({ width: 1600, height: 1000 });
    await voiti(page, STAFF.klyuch);
    await otkryt(page);
    const vkladki = page.getByRole("tablist", { name: "Язык примера" }).getByRole("tab");
    await expect(vkladki).toHaveText(D_SPISOK_MAKET.yazyki.map((y) => y.podpis));
    await expect(page.getByRole("tab", { name: "cURL" })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByText("primer.sh", { exact: true }).first()).toBeVisible();
    const shagi = page.locator("section[aria-label='Примеры кода'] [role=listitem] button");
    await expect(shagi).toHaveCount(4);
    for (const s of D_SPISOK_MAKET.shagi) await expect(shagi.nth(s.n - 1)).toContainText(s.zagolovok);
    await expect(shagi.nth(0)).toHaveAttribute("aria-current", "step");
    await shagi.nth(2).click();
    await expect(shagi.nth(2)).toHaveAttribute("aria-current", "step");
    await expect(shagi.nth(0)).not.toHaveAttribute("aria-current", "step");
    await page.getByRole("tab", { name: "Python" }).click();
    await expect(page.getByRole("tab", { name: "Python" })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByText("primer.py", { exact: true }).first()).toBeVisible();
    await expect(page.getByRole("button", { name: /^Скачать primer\.py/ })).toBeVisible();
    await expect(page.locator("section#primery-koda").getByRole("button", { name: "Копировать" }).first()).toBeVisible();
  });

  test("клавиатура: фокус доходит до шагов и вкладок языков, Enter выбирает шаг и язык, стрелка двигает фокус", async ({ page }) => {
    await page.setViewportSize({ width: 1600, height: 1000 });
    await voiti(page, STAFF.klyuch);
    await otkryt(page);
    const shag2 = page.locator("section[aria-label='Примеры кода'] [role=listitem] button").nth(1);
    await shag2.focus();
    await expect(shag2).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(shag2).toHaveAttribute("aria-current", "step");
    await page.getByRole("tab", { name: "cURL" }).focus();
    await page.keyboard.press("ArrowRight");
    await expect(page.getByRole("tab", { name: "Python" }), "стрелка переводит фокус на следующий язык").toBeFocused();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("tab", { name: "Python" }), "Enter выбирает язык").toHaveAttribute("aria-selected", "true");
  });

  for (const w of SHIRINY) {
    test(`ширина ${w}: страница помещается, плашка, вкладки и шаги видны, кадр`, async ({ page }, testInfo) => {
      await page.setViewportSize({ width: w, height: 900 });
      await voiti(page, STAFF.klyuch);
      await otkryt(page);
      await expect(plashka(page).locator("mark")).toBeVisible();
      await expect(page.getByRole("tab", { name: "cURL" })).toBeVisible();
      await expect(page.locator("section[aria-label='Примеры кода'] [role=listitem] button").first()).toBeVisible();
      if (w < 1024) {
        // на узком экране оглавление спрятано в «Разделы» — раскрывается и даёт те же 16 разделов
        await page.locator("summary", { hasText: "Разделы" }).click();
        await expect(page.getByRole("navigation", { name: "Разделы документации" }).getByRole("link")).toHaveCount(RAZDELY.length);
        if (w === 375) {
          const malye = await page.evaluate(() => {
            const sel = "section[aria-label='Примеры кода'] [role=tab], section[aria-label='Примеры кода'] [role=listitem] button";
            return [...document.querySelectorAll<HTMLElement>(sel)].filter((e) => e.getBoundingClientRect().height < 43.5).length;
          });
          expect(malye, "вкладки языков и шаги на телефоне не ниже 44 px").toBe(0);
        }
      }
      await bezGorizontalnojProkrutki(page);
      await kadr(page, testInfo, "klyuch", w);
    });
  }
});

test.describe("Кабинет · Инструкция для программиста · ключа нет (настоящий список: только отозванный и служебный)", () => {
  test("ширина 375: «Ключа нет» и «Создать ключ» на телефоне — на виду, кнопки не ниже 44 px, без горизонтальной прокрутки, кадр (до создания ключа)", async ({ page }, testInfo) => {
    await page.setViewportSize({ width: 375, height: 800 });
    await voiti(page, STAFF.bez);
    await otkryt(page);
    const p = plashka(page);
    await expect(p).toContainText("Ключа нет");
    const knopka = p.getByRole("button", { name: "Создать ключ" });
    await expect(knopka).toBeVisible();
    const h = (await knopka.boundingBox())?.height ?? 0;
    expect(h, "кнопка «Создать ключ» не ниже 44 px").toBeGreaterThanOrEqual(43.5);
    await bezGorizontalnojProkrutki(page);
    await kadr(page, testInfo, "bez-klyucha", 375);
  });

  test("админ без действующего ключа сайта: «Ключа нет» и «Создать ключ»; создание пишет настоящий ключ, плашка «Ключ подставлен», в новой вкладке — «ключ есть»", async ({ page, browser }, testInfo) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await voiti(page, STAFF.bez);
    await otkryt(page);
    const p = plashka(page);
    await expect(p).toContainText("Ключа нет");
    await expect(p.locator("mark")).toHaveCount(0);
    await expect(p.getByRole("button", { name: "Создать ключ" })).toBeVisible();
    await kadr(page, testInfo, "bez-klyucha", 1440);
    const otvet = page.waitForResponse((r) => r.url().endsWith("/api/lk/keys") && r.request().method() === "POST");
    await p.getByRole("button", { name: "Создать ключ" }).click();
    expect((await otvet).status(), "ключ создан настоящим запросом").toBe(200);
    await expect(p).toContainText("Ключ подставлен");
    await expect(p).toContainText("до закрытия вкладки");
    await expect(p.getByRole("button", { name: "Убрать ключ" })).toBeVisible();
    await expect(page.locator("section[aria-label='Примеры кода'] code").first()).not.toContainText("ВАШ_КЛЮЧ");
    // настоящие данные: новый вход (без хранилища этой вкладки) видит уже «ключ есть»
    const ctx = await browser.newContext({ baseURL: `http://127.0.0.1:${process.env.E2E_PORT ?? 3000}`, viewport: { width: 1440, height: 900 } });
    const page2 = await ctx.newPage();
    await voiti(page2, STAFF.bez);
    await otkryt(page2);
    await expect(plashka(page2).locator("mark")).toHaveText("ВАШ_КЛЮЧ");
    await expect(plashka(page2)).not.toContainText("Ключа нет");
    await ctx.close();
  });
});

test.describe("Кабинет · Инструкция для программиста · права и вход", () => {
  test("бухгалтер: документация открыта, плашка «ВАШ_КЛЮЧ → ваш ключ» без ссылки «Ключи →» и без «Создать ключ» — чужие ключи не показываем", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await voiti(page, STAFF.buh);
    await otkryt(page);
    const p = plashka(page);
    await expect(p.locator("mark")).toHaveText("ВАШ_КЛЮЧ");
    await expect(p.getByRole("link", { name: /Ключи/ })).toHaveCount(0);
    await expect(p.getByRole("button", { name: "Создать ключ" })).toHaveCount(0);
  });

  test("агент с правом API: то же, что у бухгалтера — плашка без кнопок", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await voiti(page, STAFF.agent);
    await otkryt(page);
    await expect(plashka(page).locator("mark")).toHaveText("ВАШ_КЛЮЧ");
    await expect(plashka(page).getByRole("link", { name: /Ключи/ })).toHaveCount(0);
    await expect(plashka(page).getByRole("button", { name: "Создать ключ" })).toHaveCount(0);
  });

  test("агент без права API: документации ему нет — его уводит на свою страницу", async ({ page }) => {
    await voiti(page, STAFF.agentNo);
    await page.goto(URL_DOC, { waitUntil: "networkidle" });
    expect(new URL(page.url()).pathname, "с /lk/dokumentaciya уведён").not.toBe(URL_DOC);
    await expect(page.getByRole("heading", { level: 1, name: "Инструкция для программиста" })).toHaveCount(0);
  });

  test("остановленная компания: кабинетной инструкции ей нет — её уводит на открытую /partner/api (тот же текст без меню кабинета), без ссылок на ключи и без «Создать ключ»", async ({ page }) => {
    // Так сделано сейчас: страница зовёт `partnerSession()` без `readStopped`, остановленного входа для неё «нет». Пускать ли остановленную в кабинетную инструкцию — решение не автора (вопрос в сдаче).
    await page.setViewportSize({ width: 1440, height: 900 });
    await voiti(page, STAFF.stop);
    const r = await page.goto(URL_DOC, { waitUntil: "networkidle" });
    expect(r?.status()).toBe(200);
    expect(new URL(page.url()).pathname, "остановленную с /lk/dokumentaciya уводит на открытую страницу").toBe("/partner/api");
    await expect(page.getByRole("heading", { level: 1, name: "Инструкция для программиста" })).toBeVisible();
    await expect(page.locator("section[aria-label='Примеры кода']")).toBeVisible();
    await expect(page.getByRole("link", { name: /Ключи/ })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Создать ключ" })).toHaveCount(0);
  });

  test("без входа: /lk/dokumentaciya ведёт на открытую страницу /partner/api — те же примеры, плашка без ссылок на кабинет", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    const r = await page.goto(URL_DOC, { waitUntil: "networkidle" });
    expect(r?.status()).toBe(200);
    expect(new URL(page.url()).pathname).toBe("/partner/api");
    await expect(page.getByRole("heading", { level: 1, name: "Инструкция для программиста" })).toBeVisible();
    await expect(page.locator("section[aria-label='Примеры кода']")).toBeVisible();
    await expect(page.getByRole("link", { name: /Ключи/ })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Создать ключ" })).toHaveCount(0);
  });
});
