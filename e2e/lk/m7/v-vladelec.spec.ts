// Z4244 (план Астры №650, M7 «Проверка подключения», состояние v-vladelec — вошёл владелец, компания не выбрана) на НАСТОЯЩЕЙ странице `/lk/api-proverka`.
// Экран показывает настоящие данные: список компаний — из таблицы `partners` своей одноразовой базы (`proverkaPartners`), не из литерала. Что проверяем:
//  • в базе нет компаний → серое «нет данных: в базе пока нет ни одной компании» (не зелёное), в списке только «— выберите —», все кнопки серые;
//  • в базе две компании (действующая и остановленная) → обе в списке, остановленная — после действующей и с пометкой; пока не выбрана — подсказка
//    «Выберите компанию — кнопки станут активными.» и кнопки серые; выбрали — «Проверяем от имени: …» и «Остаток» активна;
//  • `?lang=en` → подсказка по-английски (язык доходит до экрана у владельца);
//  • телефон 375 и ПК 1440 без горизонтальной прокрутки, кадр каждой ширины (`E2E_KADRY=<папка>` — копия кадров туда).
//
// КАК ЗАПУСКАТЬ (только на cpu1): СВОЯ ПУСТАЯ PostgreSQL со схемой `db/init` в `TEST_DATABASE_URL`; сервер (`next dev`) спека поднимает сама на свободном порту
// с `LK_API_PROVERKA=1`, `PARTNER_API=1` и ВЫДУМАННЫМИ телефоном/кодом/ключом владельца (на прод и стенд они не попадают). Без базы спека пропускается.
// Компании теста — с приставкой «e2e4244-», в конце удаляются.

import { spawn, type ChildProcess } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync } from "node:fs";
import { createRequire } from "node:module";
import net from "node:net";
import path from "node:path";
import { expect, test, type Browser, type BrowserContext, type Page, type TestInfo } from "@playwright/test";
import postgres from "postgres";

const KEY = "p5-z4244-test-only-owner-key-0123456789";        // ≥ 32 знаков; только для сервера этой спеки
const PHONE_DIGITS = "79005550144";                           // выдуманный
const CODE = "482944";                                        // выдуманный постоянный код
const P = "e2e4244-";
const NONE = "нет данных: в базе пока нет ни одной компании";
const HINT_RU = "Выберите компанию — кнопки станут активными.";
const HINT_EN = "Choose a company — the buttons will become active.";

let base = "";
let child: ChildProcess | null = null;
let vyvod = "";
let pg: ReturnType<typeof postgres> | null = null;

const freePort = (): Promise<number> => new Promise((res, rej) => {
  const s = net.createServer();
  s.once("error", rej);
  s.listen(0, "127.0.0.1", () => { const p = (s.address() as net.AddressInfo).port; s.close(() => res(p)); });
});

async function zhdatServer(): Promise<void> {
  const until = Date.now() + 150_000;
  while (Date.now() < until) {
    if (child?.exitCode !== null && child?.exitCode !== undefined) throw new Error(`сервер остановился (код ${child.exitCode}):\n${vyvod.slice(-1500)}`);
    try { await fetch(`${base}/admin/vhod`, { redirect: "manual" }); return; } catch { await new Promise((r) => setTimeout(r, 700)); }
  }
  throw new Error(`сервер не ответил за 150 с:\n${vyvod.slice(-1500)}`);
}

async function ownerPage(browser: Browser, width: number): Promise<{ ctx: BrowserContext; page: Page }> {
  const ctx = await browser.newContext({ viewport: { width, height: 900 }, storageState: "e2e/cookies-seen.json" });
  const r = await ctx.request.post(`${base}/admin/enter`, { headers: { "content-type": "application/json", origin: base }, data: { action: "verify", phone: `+${PHONE_DIGITS}`, code: CODE, kind: "perm" } });
  expect(r.status(), "вход по выдуманному постоянному коду").toBe(200);
  return { ctx, page: await ctx.newPage() };
}
const noHScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
async function shot(page: Page, testInfo: TestInfo, name: string): Promise<void> {
  const p = testInfo.outputPath(`${name}.png`);
  await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });   // значок «Issue» dev-сервера Next в кадр для показа не нужен
  await page.screenshot({ path: p, fullPage: true });
  await testInfo.attach(name, { path: p, contentType: "image/png" });
  if (process.env.E2E_KADRY) {
    mkdirSync(process.env.E2E_KADRY, { recursive: true });
    copyFileSync(p, path.join(process.env.E2E_KADRY, `${name}.png`));
  }
}
const btn = (page: Page, name: string) => page.getByRole("button", { name, exact: true });

test.describe("M7 · v-vladelec · «Проверка подключения» у владельца — настоящий список компаний", () => {
  test.skip(!process.env.TEST_DATABASE_URL, "нужна пустая тестовая база со схемой db/init в TEST_DATABASE_URL");
  test.describe.configure({ mode: "serial" });

  test.beforeAll(async () => {
    test.setTimeout(300_000);
    pg = postgres(process.env.TEST_DATABASE_URL!, { max: 2, onnotice: () => undefined });
    const port = await freePort();
    base = `http://127.0.0.1:${port}`;
    const next = createRequire(path.join(process.cwd(), "package.json")).resolve("next/dist/bin/next");
    // Есть сборка (.next/BUILD_ID, как в CI) — `next start`; нет — `next dev` (локально). `next dev` переписывает общую .next, и общий сервер CI
    // (`next start`) после этой спеки отдаёт страницы без рабочих скриптов: в e2e (2) поезда 4 упали 18 спеков после неё (bot.spec и др.). Правило как у postoyannyj.spec.ts.
    const built = existsSync(path.join(process.cwd(), ".next/BUILD_ID"));
    child = spawn(process.execPath, [next, built ? "start" : "dev", "-p", String(port), "-H", "127.0.0.1"], {
      cwd: process.cwd(),
      env: {
        ...process.env,
        DATABASE_URL: process.env.TEST_DATABASE_URL,
        TRIAL_OWN_KEY: KEY,
        ADMIN_PHONES: PHONE_DIGITS,
        ADMIN_CODES: `${PHONE_DIGITS}:${CODE}`,
        ADMIN_OWNER_PHONES: PHONE_DIGITS,
        LK_API_PROVERKA: "1",
        PARTNER_API: "1",
        APP_URL: base,
        NEXT_TELEMETRY_DISABLED: "1",
      },
      stdio: ["ignore", "pipe", "pipe"],
    });
    child.stdout?.on("data", (d: Buffer) => { vyvod = (vyvod + d.toString()).slice(-4000); });
    child.stderr?.on("data", (d: Buffer) => { vyvod = (vyvod + d.toString()).slice(-4000); });
    await zhdatServer();
    for (const u of ["/admin/vhod", "/admin/enter", "/lk/api-proverka"]) await fetch(`${base}${u}`, { redirect: "manual" });   // прогрев сборки страниц dev
  });
  test.afterAll(async () => {
    child?.kill();
    try { if (pg) await pg`delete from partners where id like ${P + "%"}`; } finally { await pg?.end({ timeout: 5 }); pg = null; }
  });

  for (const w of [375, 1440] as const) {
    test(`${w}: компаний в базе нет — серое «нет данных», в списке только «— выберите —», кнопки серые; без горизонтальной прокрутки; кадр`, async ({ browser }, testInfo) => {
      await pg!`delete from partners where id like ${P + "%"}`;
      const [row] = await pg!`select count(*)::int as n from partners`;
      expect(row?.n, "в одноразовой базе компаний нет").toBe(0);
      const { ctx, page } = await ownerPage(browser, w);
      await page.goto(`${base}/lk/api-proverka`, { waitUntil: "domcontentloaded" });
      await expect(page.getByRole("heading", { level: 1, name: "Проверка подключения" })).toBeVisible({ timeout: 90_000 });
      const pusto = page.getByTestId("proverka-pusto");
      await expect(pusto).toHaveText(NONE);
      await expect(pusto, "«нет данных» серым (text-tertiary), не зелёным").toHaveClass(/text-tertiary/);
      await expect(pusto).not.toHaveClass(/success|green/);
      await expect(page.getByTestId("proverka-company").locator("option"), "в списке только «— выберите —»").toHaveCount(1);
      for (const name of ["Остаток", "Статус", "Открыть тур"]) await expect(btn(page, name)).toBeDisabled();
      expect(await noHScroll(page), `без горизонтальной прокрутки на ${w}`).toBe(true);
      await shot(page, testInfo, `v-vladelec-pusto-${w}`);
      await ctx.close();
    });

    test(`${w}: две компании в базе — обе в списке, остановленная после действующей; подсказка и серые кнопки; выбор включает «Остаток»; кадр`, async ({ browser }, testInfo) => {
      await pg!`delete from partners where id like ${P + "%"}`;
      await pg!`insert into partners (id, name, mode, email, stopped) values (${P + "stop"}, ${`Аня остановлена ${w}`}, 'test', ${`${P}stop@e2e4244.example`}, true)`;
      await pg!`insert into partners (id, name, mode, email, stopped) values (${P + "work"}, ${`Яна работает ${w}`}, 'live', ${`${P}work@e2e4244.example`}, false)`;
      const { ctx, page } = await ownerPage(browser, w);
      await page.goto(`${base}/lk/api-proverka`, { waitUntil: "domcontentloaded" });
      await expect(page.getByRole("heading", { level: 1, name: "Проверка подключения" })).toBeVisible({ timeout: 90_000 });
      const sel = page.getByTestId("proverka-company");
      const labels = (await sel.locator("option").allInnerTexts()).map((t) => t.trim());
      const ours = labels.filter((t) => t.includes(String(w)));
      expect(ours[0], "действующая — первой").toContain(`Яна работает ${w}`);
      expect(ours[1], "остановленная — после неё, с пометкой").toContain(`Аня остановлена ${w}`);
      expect(ours[1]).toMatch(/останов/i);
      await expect(page.getByTestId("proverka-podskazka")).toHaveText(HINT_RU);
      await expect(page.getByTestId("proverka-pusto")).toHaveCount(0);
      for (const name of ["Остаток", "Статус"]) await expect(btn(page, name)).toBeDisabled();
      expect(await noHScroll(page), `без горизонтальной прокрутки на ${w}`).toBe(true);
      await shot(page, testInfo, `v-vladelec-podskazka-${w}`);
      await expect(async () => {                                                  // в dev страница оживает не сразу: выбор повторяем, пока не примется
        await sel.selectOption(P + "work");
        await expect(page.getByTestId("proverka-kto")).toContainText(`Яна работает ${w}`, { timeout: 3_000 });
      }).toPass({ timeout: 60_000 });
      await expect(page.getByTestId("proverka-podskazka")).toHaveCount(0);
      await expect(btn(page, "Остаток")).toBeEnabled();
      expect(await noHScroll(page), `без горизонтальной прокрутки на ${w} после выбора`).toBe(true);
      await shot(page, testInfo, `v-vladelec-vybrana-${w}`);
      await ctx.close();
    });
  }

  test("1440: ?lang=en — подсказка по-английски, русской нет (язык доходит до экрана владельца)", async ({ browser }) => {
    const { ctx, page } = await ownerPage(browser, 1440);
    await page.goto(`${base}/lk/api-proverka?lang=en`, { waitUntil: "domcontentloaded" });
    await expect(page.getByTestId("proverka-podskazka")).toHaveText(HINT_EN, { timeout: 90_000 });
    await expect(page.getByText(HINT_RU)).toHaveCount(0);
    await ctx.close();
  });
});
