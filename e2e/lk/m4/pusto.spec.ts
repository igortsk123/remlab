import { spawn, type ChildProcess } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, statSync } from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { ADMIN_COOKIE, signAdminToken } from "@/lib/admin/session";

// Z3104 · задача плана Астры № 174 (тип В, M4 «Магазины», состояние `pusto`): независимая проверка УЖЕ РАБОТАЮЩЕГО экрана «Админ → Каталог → Магазины», когда снимка каталога нет.
// Код экрана не менялся. Состояние получаем без выдуманных данных: пустая папка `CATALOG_SNAPSHOT_DIR` (конвейер c3 ещё ничего не выгружал) — ручка честно отдаёт
// пустой список и `svezhest.fidy = null`, экран показывает «Снимка каталога ещё нет» (`noCatalogSnapshot` в components/admin/magaziny/ShopsView.tsx).
// Свой сервер приложения на своём порту (собранный `next start`, если есть `.next`, иначе `next dev`), вход владельца — настоящая подписанная cookie `lk_admin`
// (ключ владельца — тестовый, только у этого сервера), отзыв входов читается из ПУСТОЙ тестовой базы (`TEST_DATABASE_URL`, таблица admin_revoked_sessions из db/init/082).
// Нет тестовой базы — проверки пропускаются с причиной (как e2e/trial*.spec.ts), а не молча зелёные.
// Кадры по ширинам — в папку `M4_KADRY_DIR` (по умолчанию `test-results/lk-m4-pusto`).

const KEY = "e2e-m4-pusto-owner-key-0123456789abcdef"; // ≥ 32 знаков, только для этого сервера
const DB = process.env.TEST_DATABASE_URL;
const KADRY = path.resolve(process.env.M4_KADRY_DIR || "test-results/lk-m4-pusto");
const WIDTHS = [375, 768, 1600, 1920] as const;
const URL_PAGE = "/admin/magaziny";
const URL_API = "/api/admin/magaziny";

let server: ChildProcess | null = null;
let base = "";
let tail = "";

const freePort = (): Promise<number> => new Promise((res, rej) => { const s = net.createServer(); s.once("error", rej); s.listen(0, "127.0.0.1", () => { const p = (s.address() as net.AddressInfo).port; s.close(() => res(p)); }); });

async function waitUp(url: string, ms: number): Promise<void> {
  const t0 = Date.now();
  for (;;) {
    try { await fetch(url, { redirect: "manual" }); return; } catch { /* ещё не слушает */ }
    if (server?.exitCode !== null && server?.exitCode !== undefined) throw new Error(`сервер приложения завершился (код ${server.exitCode}): ${tail.slice(-600)}`);
    if (Date.now() - t0 > ms) throw new Error(`сервер приложения не ответил за ${ms / 1000} с: ${tail.slice(-600)}`);
    await new Promise((r) => setTimeout(r, 500));
  }
}

test.describe.configure({ mode: "serial" });

test.beforeAll(async () => {
  test.skip(!DB, "нет TEST_DATABASE_URL — нужна ПУСТАЯ тестовая база (admin_revoked_sessions); без неё вход владельца не проверить");
  test.setTimeout(240_000);
  const snap = mkdtempSync(path.join(os.tmpdir(), "m4-pusto-snap-")); // пусто: конвейер ничего не выгружал
  const port = await freePort();
  base = `http://127.0.0.1:${port}`;
  const built = existsSync(".next/BUILD_ID");
  server = spawn("pnpm", ["exec", "next", built ? "start" : "dev", "-p", String(port), "-H", "127.0.0.1"], {
    env: { ...process.env, TRIAL_OWN_KEY: KEY, DATABASE_URL: DB!, CATALOG_SNAPSHOT_DIR: snap, REMLAB_FAKE_AI: "1", NEXT_TELEMETRY_DISABLED: "1" },
    stdio: ["ignore", "pipe", "pipe"],
  });
  const keep = (b: Buffer) => { tail = (tail + b.toString()).slice(-4000); };
  server.stdout?.on("data", keep);
  server.stderr?.on("data", keep);
  await waitUp(`${base}/api/health`, 120_000);
  mkdirSync(KADRY, { recursive: true });
});

test.afterAll(() => { server?.kill("SIGTERM"); });

// Окружение только с ключом владельца: у типа ProcessEnv есть обязательное NODE_ENV, поэтому прямое приведение даёт TS2352.
const envKlyucha = (klyuch: string): NodeJS.ProcessEnv => ({ TRIAL_OWN_KEY: klyuch }) as unknown as NodeJS.ProcessEnv;

const vhod = (): { name: string; value: string; url: string; httpOnly: boolean }[] => {
  const v = signAdminToken(Date.now(), envKlyucha(KEY), "+79000000067");
  if (!v) throw new Error("не получилось подписать вход владельца");
  return [{ name: ADMIN_COOKIE, value: v, url: base, httpOnly: true }];
};

async function otkryt(page: Page): Promise<void> {
  await page.context().addCookies(vhod());
  const r = await page.goto(base + URL_PAGE);
  expect(r?.status(), "страница «Магазины» с входом владельца").toBe(200);
  await expect(page.getByText("Снимка каталога ещё нет")).toBeVisible(); // дождаться загрузки данных (до этого «Загружаем магазины…»)
  // заголовок — ПОСЛЕ загрузки: у экрана загрузки и у готового списка он рисуется в разных местах кода, проверять надо готовый (мутант g)
  await expect(page.getByRole("heading", { level: 1, name: "Магазины" })).toBeVisible();
}

test.describe("M4 Магазины · pusto (снимка каталога ещё нет)", () => {
  test("права: без входа и с чужой подписью страница и ручка закрыты (404), список не виден", async ({ page, request }) => {
    test.setTimeout(120_000); // первая страница в dev-режиме собирается около 30 с — запас поверх общих 30 с
    const r = await page.goto(base + URL_PAGE);
    expect(r?.status()).toBe(404);
    await expect(page.getByText("Снимка каталога ещё нет")).toHaveCount(0);
    expect((await request.get(base + URL_API)).status()).toBe(404);
    const ch = signAdminToken(Date.now(), envKlyucha("e2e-chuzhoj-klyuch-0123456789abcdefghij"), "+79000000067")!;
    expect((await request.get(base + URL_API, { headers: { cookie: `${ADMIN_COOKIE}=${ch}` } })).status(), "cookie, подписанная чужим ключом").toBe(404);
    const stara = signAdminToken(Date.now() - 3 * 60 * 60 * 1000, envKlyucha(KEY), "+79000000067")!;
    expect((await request.get(base + URL_API, { headers: { cookie: `${ADMIN_COOKIE}=${stara}` } })).status(), "просроченный вход").toBe(404);
  });

  test("права: владелец с настоящим входом видит страницу, ручка отдаёт 200 и пустой список без ошибки", async ({ page, request }) => {
    const [c] = vhod();
    const r = await request.get(base + URL_API, { headers: { cookie: `${c!.name}=${c!.value}` } });
    expect(r.status()).toBe(200);
    const j = await r.json();
    expect(j.magaziny).toEqual([]);
    expect(j.svezhest.fidy, "времени выгрузки нет — это и есть «снимка ещё нет»").toBeNull();
    await otkryt(page);
  });

  test("состав: шапка, три числа «нет данных», карточка «Снимка каталога ещё нет», нет таблицы, нет строк и нет надписи «Магазинов нет»", async ({ page }) => {
    await page.setViewportSize({ width: 1600, height: 900 });
    await otkryt(page);
    await expect(page.getByText("Список появится после первой выгрузки каталога.")).toBeVisible();
    for (const label of ["Товаров", "Модель есть", "Требуют внимания"]) {
      const dt = page.locator("dt", { hasText: label });
      await expect(dt, `плитка «${label}»`).toBeVisible();
      await expect(dt.locator("xpath=following-sibling::dd[1]"), `«${label}»: вместо нуля — «нет данных»`).toHaveText("нет данных");
    }
    await expect(page.getByText("Магазинов нет")).toHaveCount(0);
    await expect(page.getByRole("table")).toHaveCount(0);
    await expect(page.locator('main a[href^="/admin/magaziny/"]')).toHaveCount(0);
    await expect(page.getByText("Загружаем магазины…")).toHaveCount(0);
    await expect(page.getByText(/не удалось|ошибк/i)).toHaveCount(0);
  });

  test("действия: в меню Админа «Магазины» отмечен как текущий и ведёт на тот же адрес; остальные пункты каталога на месте", async ({ page }) => {
    await page.setViewportSize({ width: 1600, height: 900 });
    await otkryt(page);
    const cur = page.locator('a[href="/admin/magaziny"]').first();
    await expect(cur).toBeVisible();
    await expect(cur).toHaveAttribute("aria-current", /page|true/);
    // пункты каталога из настоящего меню (components/lk/menu.ts); «Группы товаров» и др. из макета в меню ещё нет — это не состояние pusto, а другие экраны
    for (const name of ["Проверка мешей", "Проверка вырезок", "Ссылки покупателей"]) await expect(page.getByRole("link", { name }).first(), `пункт «${name}»`).toBeVisible();
    // действие «перейти и вернуться»: пустое состояние не залипает
    await page.getByRole("link", { name: "Инструкция для программиста" }).first().click();
    await page.waitForURL((u) => !u.pathname.startsWith(URL_PAGE));
    await page.goBack();
    await expect(page.getByText("Снимка каталога ещё нет")).toBeVisible();
  });

  for (const w of WIDTHS) {
    test(`ширина ${w}: нет горизонтальной прокрутки, карточка и числа в пределах экрана, кадр сохранён`, async ({ page }) => {
      await page.setViewportSize({ width: w, height: w <= 768 ? 900 : 1000 });
      await otkryt(page);
      const m = await page.evaluate(() => {
        const de = document.documentElement;
        const card = Array.from(document.querySelectorAll("p")).find((p) => p.textContent === "Снимка каталога ещё нет")!.parentElement!.getBoundingClientRect();
        const dds = Array.from(document.querySelectorAll("dd")).map((d) => d.getBoundingClientRect());
        return { sw: de.scrollWidth, cw: de.clientWidth, bodySw: document.body.scrollWidth, card: { x: card.x, r: card.right }, dds: dds.map((d) => ({ x: d.x, r: d.right })) };
      });
      expect(m.sw, `${w}: прокрутка вбок (scrollWidth ${m.sw} > ${m.cw})`).toBeLessThanOrEqual(m.cw);
      expect(m.bodySw, `${w}: body шире экрана`).toBeLessThanOrEqual(m.cw);
      expect(m.card.x, `${w}: карточка левее экрана`).toBeGreaterThanOrEqual(0);
      expect(m.card.r, `${w}: карточка правее экрана`).toBeLessThanOrEqual(w + 0.5);
      for (const d of m.dds) { expect(d.x).toBeGreaterThanOrEqual(0); expect(d.r, `${w}: число в шапке вылезает`).toBeLessThanOrEqual(w + 0.5); }
      const file = path.join(KADRY, `pusto-${w}.png`);
      await page.screenshot({ path: file, fullPage: true });
      expect(statSync(file).size, `${w}: кадр не пустой`).toBeGreaterThan(3000);
      console.log(`КАДР ${w}: ${file} (${statSync(file).size} байт)`);
    });
  }

  for (const w of [375, 1600] as const) {
    test(`доступность ${w}: у каждой ссылки и кнопки есть название, один заголовок первого уровня, клавиатура доходит до страницы и фокус виден`, async ({ page }) => {
      await page.setViewportSize({ width: w, height: 900 });
      await otkryt(page);
      const bad = await page.evaluate(() => {
        const name = (e: Element): string => (e.getAttribute("aria-label") || e.getAttribute("title") || (e as HTMLElement).innerText || e.textContent || "").trim()
          || Array.from(e.querySelectorAll("img[alt],svg[aria-label],[aria-label]")).map((x) => x.getAttribute("alt") || x.getAttribute("aria-label") || "").join("").trim();
        return Array.from(document.querySelectorAll("a[href],button,[role=button]")).filter((e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && !name(e); })
          .map((e) => e.outerHTML.slice(0, 120));
      });
      expect(bad, `${w}: видимые ссылки/кнопки без названия`).toEqual([]);
      expect(await page.getByRole("heading", { level: 1 }).count(), "один h1").toBe(1);
      await page.mouse.click(1, 1);
      const kuda: string[] = [];
      for (let i = 0; i < 8; i++) {
        await page.keyboard.press("Tab");
        const f = await page.evaluate(() => {
          const e = document.activeElement as HTMLElement | null;
          if (!e || e === document.body) return null;
          const s = getComputedStyle(e); const r = e.getBoundingClientRect();
          return { tag: e.tagName, vidno: r.width > 0 && r.height > 0, ring: (s.outlineStyle !== "none" && parseFloat(s.outlineWidth) > 0) || (s.boxShadow !== "none" && s.boxShadow !== "") };
        });
        if (!f) continue;
        kuda.push(`${f.tag}:${f.ring ? "кольцо" : "БЕЗ"}`);
        expect(f.vidno, `${w}: фокус на невидимом элементе`).toBe(true);
        expect(f.ring, `${w}: у сфокусированного ${f.tag} не видно кольца фокуса`).toBe(true);
      }
      expect(kuda.length, `${w}: Tab не нашёл ни одного элемента`).toBeGreaterThan(0);
      console.log(`ФОКУС ${w}: ${kuda.join(" → ")}`);
    });
  }
});
