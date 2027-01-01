// Z4242 (план Астры №644, M7 «Проверка подключения», состояние v-otvety — все четыре шага пройдены) на НАСТОЯЩЕЙ странице `/lk/api-proverka`:
// владелец (вход «Админ») проверяет от имени тестовой компании; «Остаток», «Загрузить планировку», «Статус» идут через настоящий API партнёров
// служебным ключом компании (`lib/lk/api-proverka.ts`), ответы и «Показать сырой ответ» — то, что ответил API. Что проверяем:
// остаток = пополнение компании в базе; выбранный файл — имя и размер («Файл: … · 2,4 МБ», макет m7); загрузка списывает ровно одну планировку
// (остаток −1 и в ответе, и в базе); статус готового задания — «Готово», кнопка «Открыть тур» активна и ведёт на тур этого задания; телефон 375 и ПК 1440
// без горизонтальной прокрутки, кадр каждой ширины.
//
// КАК ЗАПУСКАТЬ (только на cpu1): СВОЯ ПУСТАЯ PostgreSQL со схемой `db/init`, сервер приложения на ней (основной webServer конфига) с
// `LK_API_PROVERKA=1`, `PARTNER_API=1`, `APP_URL` = адрес этого сервера, `TRIAL_DIR`, тестовыми `ADMIN_PHONES`/`ADMIN_CODES`/`ADMIN_OWNER_PHONES`,
// `TRIAL_OWN_KEY` (≥ 32 знаков) — значения условные — и `E2E_LK_ADMIN=1`, `E2E_LK_DB` = адрес этой базы. Без этой связки файл пропускается.
// Готовность задания («Готово») здесь ставит сам тест в СВОЕЙ одноразовой базе (воркер чтения в прогоне не нужен): статус done и срок результата.
// Компании и задания теста — с приставкой «e2ev»/номером «e2ev-…», в конце удаляются.

import { test, expect, type Browser, type BrowserContext, type Page, type TestInfo } from "@playwright/test";
import { copyFileSync, mkdirSync, statSync } from "node:fs";
import path from "node:path";
import postgres from "postgres";

const OWNER = { phone: "+79000000001", code: "111111" };
const DB = process.env.E2E_LK_DB;
const ON = process.env.E2E_LK_ADMIN === "1" && !!DB && process.env.LK_API_PROVERKA === "1";
const FILE = "tests/fixtures/trial-ask-sheet.jpg";
const TOPUP = 200;

let pg: ReturnType<typeof postgres> | null = null;

async function adminPage(browser: Browser, base: string, width: number): Promise<{ ctx: BrowserContext; page: Page }> {
  const ctx = await browser.newContext({ viewport: { width, height: 900 }, storageState: "e2e/cookies-seen.json" });
  const r = await ctx.request.post(`${base}/admin/enter`, { headers: { "content-type": "application/json", origin: base }, data: { action: "verify", phone: OWNER.phone, code: OWNER.code, kind: "perm" } });
  expect(r.status(), "вход по тестовому постоянному коду").toBe(200);
  return { ctx, page: await ctx.newPage() };
}
const noHScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
async function shot(page: Page, testInfo: TestInfo, name: string): Promise<void> {
  const p = testInfo.outputPath(`${name}.png`);
  await page.screenshot({ path: p, fullPage: true });
  await testInfo.attach(name, { path: p, contentType: "image/png" });
  if (process.env.E2E_KADRY) {
    mkdirSync(process.env.E2E_KADRY, { recursive: true });
    copyFileSync(p, path.join(process.env.E2E_KADRY, `${name}.png`));
  }
}
const card = (page: Page, title: RegExp) => page.locator("section").filter({ has: page.getByRole("heading", { level: 2, name: title }) });
/** Ответ под карточкой: текст и сырой ответ («HTTP nnn» + JSON). */
async function answer(page: Page, title: RegExp): Promise<{ text: string; raw: string }> {
  const a = card(page, title).getByTestId("proverka-otvet");
  await expect(a).toBeVisible({ timeout: 60_000 });
  const text = (await a.getByRole("status").innerText()).trim();
  await a.locator("summary").click();
  const raw = await a.locator("pre").innerText();
  return { text, raw };
}
/** Размер файла так, как его пишет экран (`razmer`): «2,4 МБ» / «850 КБ». */
const sizeRu = (bytes: number) => (bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} КБ` : `${(bytes / 1024 / 1024).toFixed(1).replace(".", ",")} МБ`);

test.describe("M7 · v-otvety · «Проверка подключения» — все четыре шага на настоящем API", () => {
  test.describe.configure({ mode: "serial" });
  test.skip(!ON, "нужны E2E_LK_DB (своя пустая база), LK_API_PROVERKA=1, PARTNER_API=1, APP_URL, тестовые ADMIN_* и E2E_LK_ADMIN=1 — см. шапку файла");

  test.beforeAll(async () => {
    pg = postgres(DB!, { max: 2, onnotice: () => undefined });
  });
  test.afterAll(async () => {
    try {
      if (pg) {
        await pg`delete from partner_limit_ledger where partner_id like 'e2ev-%'`;
        await pg`delete from trial_jobs where partner_id like 'e2ev-%'`;
        await pg`delete from partner_keys where partner_id like 'e2ev-%'`;
        await pg`delete from partners where id like 'e2ev-%'`;
      }
    } finally {
      await pg?.end({ timeout: 5 });
      pg = null;
    }
  });

  for (const w of [375, 1440] as const) {
    test(`${w}: остаток, файл с размером, загрузка (−1), статус «Готово», «Открыть тур» — ответы настоящего API; без горизонтальной прокрутки; кадр`, async ({ browser, baseURL }, testInfo) => {
      const id = `e2ev-${w}`;
      await pg!`insert into partners (id, name, mode, email) values (${id}, ${`Ромашка E2E ${w}`}, 'test', ${`${id}@e2ev.example`}) on conflict (id) do nothing`;
      await pg!`insert into partner_limit_ledger (partner_id, kind, qty) values (${id}, 'test', ${TOPUP})`;
      const { ctx, page } = await adminPage(browser, baseURL!, w);
      await page.goto(`/lk/api-proverka?p=${id}`, { waitUntil: "domcontentloaded" });
      await expect(page.getByRole("heading", { level: 1, name: "Проверка подключения" })).toBeVisible({ timeout: 60_000 });
      await expect(page.getByTestId("proverka-kto")).toContainText(`Ромашка E2E ${w}`);

      // 1. Остаток — пополнение компании в базе
      await card(page, /Остаток/).getByRole("button", { name: "Остаток" }).click();
      const lim = await answer(page, /Остаток/);
      expect(lim.text).toMatch(new RegExp(`^Осталось ${TOPUP} планировок из ${TOPUP}\\.`));
      expect(lim.raw).toMatch(/^HTTP 200\n/);
      expect(JSON.parse(lim.raw.replace(/^HTTP \d+\n/, ""))).toMatchObject({ remaining: TOPUP, total: TOPUP });

      // 2. Файл: имя и размер — как в макете; загрузка списывает одну планировку
      const send = card(page, /Загрузить планировку/);
      await send.locator('input[type="file"]').setInputFiles(FILE);
      await expect(send.getByText(`Файл: ${path.basename(FILE)} · ${sizeRu(statSync(FILE).size)}`)).toBeVisible();
      const ref = `e2ev-${w}-1`;
      await send.getByLabel("Номер (необязательно)").fill(ref);
      await send.getByRole("button", { name: "Загрузить планировку" }).click();
      const up = await answer(page, /Загрузить планировку/);
      expect(up.text).toBe(`Принято. Номер ${ref}, осталось ${TOPUP - 1}.`);
      expect(up.raw).toMatch(/^HTTP 201\n/);
      const upBody = JSON.parse(up.raw.replace(/^HTTP \d+\n/, "")) as { id: string; remaining: number };
      expect(upBody.remaining).toBe(TOPUP - 1);
      const [bal] = await pg!`select coalesce(sum(qty), 0)::int as n from partner_limit_ledger where partner_id = ${id}`;
      expect(bal?.n, "в базе списана ровно одна планировка").toBe(TOPUP - 1);

      // до «Готово» тур закрыт: кнопка неактивна, подсказка «станет активной»
      const tour0 = card(page, /Открыть тур/);
      await expect(tour0.getByRole("button", { name: "Открыть тур" })).toBeDisabled();
      await expect(tour0.getByText("Кнопка станет активной, когда статус — «Готово».")).toBeVisible();

      // 3. Статус: задание готово (ставим в своей одноразовой базе — воркера в прогоне нет)
      await pg!`update trial_jobs set status = 'done', stage = 'done', finished_at = now(), result_expires_at = now() + interval '7 days' where id = ${upBody.id} and partner_id = ${id}`;
      const st = card(page, /Статус/);
      await expect(st.getByTestId("proverka-recent")).toBeVisible();
      await st.getByRole("button", { name: "Статус" }).click();
      const sa = await answer(page, /Статус/);
      expect(sa.text).toBe("Готово");
      const stBody = JSON.parse(sa.raw.replace(/^HTTP \d+\n/, "")) as { status: string; tourUrl: string | null };
      expect(stBody.status).toBe("ready");
      expect(stBody.tourUrl, "ссылка на тур этого задания").toContain(`/try/${upBody.id}/tour`);

      // 4. Открыть тур — активна, подпись «Откроется в новой вкладке», ведёт на тур этого задания
      const tour = card(page, /Открыть тур/);
      await expect(tour.getByRole("button", { name: "Открыть тур" })).toBeEnabled();
      await expect(tour.getByText(/Откроется в новой вкладке/)).toBeVisible();
      const [popup] = await Promise.all([page.waitForEvent("popup"), tour.getByRole("button", { name: "Открыть тур" }).click()]);
      expect(popup.url()).toContain(`/try/${upBody.id}/tour`);
      await popup.close();

      expect(await noHScroll(page), `без горизонтальной прокрутки на ${w}`).toBe(true);
      await shot(page, testInfo, `v-otvety-${w}`);
      await ctx.close();
    });
  }
});
