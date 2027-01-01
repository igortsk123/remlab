// Z3298 (план Астры №477, тип В): независимая e2e-проверка состояния «u-pusto» экрана M3 «Все загрузки» (Админ, `/admin/uploads`) — «загрузок пока нет».
// Код экрана не менялся. Состояние получается на СВОЕЙ ПУСТОЙ базе, ничего не выдумывается: список сам пуст, пока никто ничего не загрузил.
//
// Что нужно для запуска: только `TEST_DATABASE_URL` (пользователь с правом создавать базы). Без неё вся спека пропускается — как у `e2e/lk/vhod/postoyannyj.spec.ts`.
// Спека сама: создаёт отдельную пустую базу рядом (`create database` + `db/init`; в общей базе части CI уже лежат строки других спек, «пусто» там не гарантировано),
// поднимает СВОЙ сервер на свободном порту (есть сборка `.next/BUILD_ID` — `next start`, иначе `next dev`) с ВЫДУМАННЫМИ тестовым телефоном и кодом Админа
// (`ADMIN_PHONES` / `ADMIN_CODES`) и ключом `TRIAL_OWN_KEY` — на прод и стенд они не попадают — и в конце гасит сервер и удаляет свою базу.
// Общий сервер `playwright.config` не используется: ему пара Админа не задана.

import { spawn, type ChildProcess } from "node:child_process";
import { existsSync, promises as fs } from "node:fs";
import { createRequire } from "node:module";
import net from "node:net";
import path from "node:path";
import { expect, test, type BrowserContext, type Page, type TestInfo } from "@playwright/test";
import postgres from "postgres";

const DB = process.env.TEST_DATABASE_URL;
const KEY = "z3298-test-only-owner-key-0123456789abcdef";   // ≥ 32 знаков; только для сервера этой спеки
const PHONE = "79005550198";                                // выдуманный телефон Админа, только для сервера этой спеки
const CODE = "482916";                                      // выдуманный постоянный код
const BUILT = existsSync(path.join(process.cwd(), ".next/BUILD_ID"));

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

let base = "";
let child: ChildProcess | null = null;
let vyvod = "";
let admin: ReturnType<typeof postgres> | null = null;
let dbName = "";

const freePort = (): Promise<number> => new Promise((res, rej) => {
  const s = net.createServer();
  s.once("error", rej);
  s.listen(0, "127.0.0.1", () => { const p = (s.address() as net.AddressInfo).port; s.close(() => res(p)); });
});

/** Отдельная пустая база со схемой `db/init` (как `tests/unit/trial-dorabotka-worker.test.ts`); возвращает её адрес. */
async function sozdatBazu(): Promise<string> {
  admin = postgres(DB!, { max: 1, onnotice: () => undefined });
  dbName = `z3298_${process.pid}_${Date.now().toString(36)}`;
  for (let i = 0; ; i++) {   // одновременное `create database` из двух процессов даёт отказ «шаблон занят» — пробуем ещё
    try { await admin.unsafe(`create database ${dbName}`); break; } catch (e) { if (i >= 4) throw e; await new Promise((r) => setTimeout(r, 1500)); }
  }
  const own = new URL(DB!);
  own.pathname = `/${dbName}`;
  const pg = postgres(own.toString(), { max: 1, onnotice: () => undefined });
  try {
    await pg.unsafe("create extension if not exists vector").catch(() => undefined);
    const dir = path.join(process.cwd(), "db/init");
    for (const f of (await fs.readdir(dir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) await pg.unsafe(await fs.readFile(path.join(dir, f), "utf8"));
    const [row] = await pg`select count(*)::int as n from trial_jobs`;
    expect(row?.n, "своя база пуста: загрузок нет").toBe(0);
  } finally { await pg.end(); }
  return own.toString();
}

async function zhdatServer(): Promise<void> {
  const until = Date.now() + 150_000;
  while (Date.now() < until) {
    if (child?.exitCode !== null && child?.exitCode !== undefined) throw new Error(`сервер остановился (код ${child.exitCode}):\n${vyvod.slice(-1500)}`);
    try { await fetch(`${base}/admin/vhod`, { redirect: "manual" }); return; } catch { await new Promise((r) => setTimeout(r, 700)); }
  }
  throw new Error(`сервер не ответил за 150 с:\n${vyvod.slice(-1500)}`);
}

async function loginAdmin(context: BrowserContext): Promise<void> {
  const r = await context.request.post(`${base}/admin/enter`, {
    headers: { "content-type": "application/json", origin: base },
    data: { action: "verify", phone: PHONE, code: CODE, kind: "perm" },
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
  const r = await page.goto(`${base}/admin/uploads`, { waitUntil: "networkidle" });
  expect(r?.status(), "страница открылась").toBe(200);
  // текст стоит в вёрстке дважды (таблица для ПК и карточки для телефона, одна из них скрыта) — видимой должна быть ровно одна
  await expect(page.getByText(EMPTY_TITLE, { exact: true }).locator("visible=true")).toHaveCount(1);
}

const snap = async (page: Page, testInfo: TestInfo, w: number) => {
  const file = testInfo.outputPath(`u-pusto-${w}.png`);
  await page.screenshot({ path: file, fullPage: true });
  await testInfo.attach(`u-pusto-${w}`, { path: file, contentType: "image/png" });
};

test.describe("M3 «Все загрузки» · u-pusto (загрузок пока нет)", () => {
  test.skip(!DB, "нужна тестовая база в TEST_DATABASE_URL (спека сама создаёт в ней свою пустую базу и сервер с выдуманной парой Админа)");
  test.describe.configure({ mode: "serial" });

  test.beforeAll(async () => {
    test.setTimeout(300_000);
    const url = await sozdatBazu();
    const port = await freePort();
    base = `http://127.0.0.1:${port}`;
    const next = createRequire(path.join(process.cwd(), "package.json")).resolve("next/dist/bin/next");
    // есть сборка — `next start`: `next dev` в той же папке переписал бы общую `.next` и уронил соседние проверки (правило — как у `e2e/lk/m4/pusto.spec.ts`)
    child = spawn(process.execPath, [next, BUILT ? "start" : "dev", "-p", String(port), "-H", "127.0.0.1"], {
      cwd: process.cwd(),
      env: { ...process.env, DATABASE_URL: url, TRIAL_OWN_KEY: KEY, ADMIN_PHONES: PHONE, ADMIN_CODES: `${PHONE}:${CODE}`, REMLAB_FAKE_AI: "1", NEXT_TELEMETRY_DISABLED: "1" },
      stdio: ["ignore", "pipe", "pipe"],
    });
    child.stdout?.on("data", (d: Buffer) => { vyvod = (vyvod + d.toString()).slice(-4000); });
    child.stderr?.on("data", (d: Buffer) => { vyvod = (vyvod + d.toString()).slice(-4000); });
    await zhdatServer();
    // прогрев: первая сборка страницы и ручек в dev занимает десятки секунд — не в счёт проверок
    for (const u of ["/admin/vhod", "/admin/uploads", "/api/admin/uploads"]) await fetch(`${base}${u}`, { redirect: "manual" });
  });
  test.afterAll(async () => {
    child?.kill();
    if (dbName) await admin?.unsafe(`drop database if exists ${dbName} with (force)`).catch(() => undefined);
    await admin?.end();
  });

  test("права: без входа и с чужой cookie экрана и списка нет (404), неверный код не пускает, верный — пускает", async ({ browser }) => {
    const anon = await browser.newContext({ storageState: { cookies: [], origins: [] } });
    expect((await anon.request.get(`${base}/admin/uploads`)).status(), "страница без входа").toBe(404);
    expect((await anon.request.get(`${base}/api/admin/uploads`)).status(), "список без входа").toBe(404);
    await anon.addCookies([{ name: "lk_admin", value: "9999999999999.podelka.00", url: base }]);
    expect((await anon.request.get(`${base}/admin/uploads`)).status(), "страница с чужой cookie").toBe(404);
    expect((await anon.request.get(`${base}/api/admin/uploads`)).status(), "список с чужой cookie").toBe(404);
    const bad = await anon.request.post(`${base}/admin/enter`, {
      headers: { "content-type": "application/json", origin: base },
      data: { action: "verify", phone: PHONE, code: "000000", kind: "perm" },
    });
    expect([401, 429], "неверный код").toContain(bad.status());
    expect((await anon.cookies()).some((c) => c.name === "lk_admin" && c.value.length > 30 && !c.value.includes("podelka"))).toBe(false);
    await anon.close();

    const ok = await browser.newContext({ storageState: { cookies: [], origins: [] } });
    await loginAdmin(ok);
    expect((await ok.request.get(`${base}/admin/uploads`, { headers: await adminCookie(ok) })).status(), "страница после входа").toBe(200);
    expect((await ok.request.get(`${base}/api/admin/uploads`, { headers: await adminCookie(ok) })).status(), "список после входа").toBe(200);
    await ok.close();
  });

  test("данные: на пустой базе список пуст (ни строк, ни итога), «за 30 дней» — ноль", async ({ context }) => {
    await loginAdmin(context);
    const r = await context.request.get(`${base}/api/admin/uploads`, { headers: await adminCookie(context) });
    expect(r.status()).toBe(200);
    const body = (await r.json()) as { items: unknown[]; total: number; stats: { n30: number; today: number } };
    expect(body.items).toEqual([]);
    expect(body.total).toBe(0);
    expect(body.stats.n30).toBe(0);
    expect(body.stats.today).toBe(0);
  });

  for (const { w, h } of WIDTHS) {
    test(`вид ${w}: заголовок, «Загрузок пока нет» и пояснение, без таблицы и «Выгрузить в Excel», без горизонтальной прокрутки, кадр`, async ({ context, page }, testInfo) => {
      await loginAdmin(context);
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

  test("доступность: у каждой видимой кнопки и ссылки есть название; Tab ставит фокус внутрь страницы; на телефоне кнопка меню ≥ 44 px", async ({ context, page }) => {
    await loginAdmin(context);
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
