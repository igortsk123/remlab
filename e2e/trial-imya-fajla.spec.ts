import { promises as fs } from "node:fs";
import path from "node:path";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import postgres from "postgres";
import { TRIAL_DB, TRIAL_ETAZHI_BASE, TRIAL_TOKEN } from "./trial-env";

// /try: имя файла → ссылка Этажей в поле объявления → «Взято с сайта» под таблицей (T-try-imya-fajla, владелец TG 2247/2267/2268).
// Форма сама вписывает `https://voronezh.etagi.com/realty/9786631/` в пустое поле при выборе `voronezh-9786631.jpeg` (видно, можно стереть; свой текст
// человека не трогает) → ссылка уходит текстом объявления → поддельный воркер присылает таблицу с общей 87,5 и `sajt` → строка «Взято с сайта Этажей:
// характеристики — общая 87,5 м², кухня 12 м² — объявление» (метка источника — T-tablica, TG 2357). Поиск в наших index.csv — сторона воркера (tests/floorplan/test_try_imya_fajla.py).
// Снимки 375×667 и 1440×900 — при заданной TRY_SNIMKI (папка). Без TEST_DATABASE_URL — пропуск.
test.skip(!TRIAL_DB, "нужна TEST_DATABASE_URL");
test.describe.configure({ mode: "serial" });

const BASE = TRIAL_ETAZHI_BASE;
const SHEET = path.join(process.cwd(), "tests/fixtures/trial-ask-sheet.jpg");     // настоящий JPEG-лист — под именем из нашего сбора
const LINK = "https://voronezh.etagi.com/realty/9786631/";
const AUTH = { Authorization: `Bearer ${TRIAL_TOKEN}` };
const VIEWS = [{ tag: "375x667", width: 375, height: 667 }, { tag: "1440x900", width: 1440, height: 900 }];
let pg: ReturnType<typeof postgres>;

test.beforeAll(async () => {
  pg = postgres(TRIAL_DB!, { max: 2, onnotice: () => undefined });
  const dir = path.join(process.cwd(), "db/init");
  await pg.begin(async (tx) => {
    await tx`select pg_advisory_xact_lock(2026110999)`;
    for (const f of (await fs.readdir(dir)).filter((n) => /^\d{3}-.*\.sql$/.test(n)).sort()) await tx.unsafe(await fs.readFile(path.join(dir, f), "utf8"));
  });
  await pg`update trial_jobs set status = 'cancelled', finished_at = now(), lease_until = null where status in ('queued', 'running')`;
});
test.afterAll(async () => { await pg?.end(); });

type Claimed = { id: string; attempt: number; leaseToken: string; listingText: string | null };
const ip = () => `10.8.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}`;
const c = (v: number | null, src: string | null = v === null ? null : "plan") => ({ v, yellow: false, why: null, src });
const DOC = {
  v: 1, title: ["Вот что удалось найти на плане.", "Проверьте цифры: можно поправить любую клетку или сразу нажать «Далее»."],
  cols: ["Комната", "Длина", "Ширина", "Площадь"], note: null, empty: null,
  rows: [
    { n: 0, name: "Кухня", outside: false, cells: { dlina: c(4.0), shirina: c(3.0), ploshchad: c(12, "listing") } },
    { n: 1, name: "Комната 1", outside: false, cells: { dlina: c(5.1), shirina: c(3.4), ploshchad: c(17.3) } },
  ],
  total: { name: "Общая площадь (без балкона и лоджии)", cell: { v: 87.5, yellow: true, why: "проверьте: из объявления", src: "listing" }, living: null },
  asks: [],
};
const SAJT = { url: LINK, rooms: 3, total: 87.5, living: null, kitchen: 12 };

async function snap(page: Page, name: string) {
  const dir = process.env.TRY_SNIMKI;
  if (!dir) return;
  await fs.mkdir(dir, { recursive: true });
  for (const v of VIEWS) {
    await page.setViewportSize({ width: v.width, height: v.height });
    await page.waitForTimeout(250);
    await page.screenshot({ path: path.join(dir, `${name}-${v.tag}.png`), fullPage: true });
  }
  await page.setViewportSize({ width: 1280, height: 800 });
}

async function claim(api: APIRequestContext): Promise<Claimed> {
  const r = await api.post(`${BASE}/api/trial/worker/claim`, { headers: AUTH, data: { workerId: "e2e-imya", version: "e2e" } });
  expect(r.status()).toBe(200);
  return ((await r.json()) as { job: Claimed }).job;
}

async function toTable(page: Page, api: APIRequestContext, doc: unknown): Promise<string | null> {
  await page.locator("form").getByRole("button", { name: "Загрузить план" }).click();
  await page.waitForURL(/\/try\/[A-Za-z0-9_-]{22}\?k=/, { timeout: 15_000 });
  const id = new URL(page.url()).pathname.split("/").pop()!;
  const a = await claim(api);
  expect(a.id).toBe(id);
  const sent = await api.post(`${BASE}/api/trial/worker/komnaty`, { headers: AUTH, data: { id, attempt: a.attempt, leaseToken: a.leaseToken, doc } });
  expect(sent.status(), await sent.text()).toBe(200);
  await expect(page.getByTestId("trial-komnaty")).toBeVisible({ timeout: 15_000 });
  return a.listingText;
}

test("имя voronezh-9786631.jpeg → ссылка в поле → «Взято с сайта Этажей» и 87,5 в общей площади", async ({ page, request }) => {
  const jpeg = await fs.readFile(SHEET);
  await page.setExtraHTTPHeaders({ "x-forwarded-for": ip() });
  await page.goto(`${BASE}/try?lang=ru`);
  const file = page.locator('input[type="file"]');
  const field = page.getByTestId("try-listing");
  await file.setInputFiles({ name: "voronezh-9786631.jpeg", mimeType: "image/jpeg", buffer: jpeg });
  await expect(field).toBeVisible();                                                // поле раскрыто и на телефоне — ссылку видно
  await expect(field).toHaveValue(LINK);
  await snap(page, "imya-ssylka-v-pole");
  await file.setInputFiles({ name: "plan-K.jpeg", mimeType: "image/jpeg", buffer: jpeg });
  await expect(field).toHaveValue("");                                              // другой файл — нашу ссылку убрали
  await field.fill("кухня 9 м²");
  await file.setInputFiles({ name: "voronezh-9786631.jpeg", mimeType: "image/jpeg", buffer: jpeg });
  await expect(field).toHaveValue("кухня 9 м²");                                    // текст человека не трогаем
  await field.fill("");
  await file.setInputFiles({ name: "voronezh-9786631.jpeg", mimeType: "image/jpeg", buffer: jpeg });
  await expect(field).toHaveValue(LINK);

  expect(await toTable(page, request, { ...DOC, sajt: SAJT })).toBe(LINK);          // ссылка ушла воркеру текстом объявления
  const form = page.getByTestId("trial-komnaty");
  const line = form.getByTestId("komnaty-sajt");
  await expect(line).toHaveText("Взято с сайта Этажей: характеристики — общая 87,5 м², кухня 12 м² — объявление");
  await expect(line.getByRole("link", { name: "объявление" })).toHaveAttribute("href", LINK);
  await expect(form.getByLabel(DOC.total.name)).toHaveValue("87,5");               // проверка площадей — та же общая
  await expect(form.getByLabel("Кухня: Площадь")).toHaveValue("12");
  await snap(page, "e2-vzyato-s-sajta");
  // фоновая сверка OCR (T-try-bystro-tablica) шлёт документ без `sajt` — строка «Взято с сайта» остаётся (сверка меняет только подсветку)
  const id = new URL(page.url()).pathname.split("/").pop()!;
  const sv = await request.post(`${BASE}/api/trial/worker/komnaty/sverka`, { headers: AUTH, data: { id, doc: { ...DOC, sverka: null } } });
  expect(sv.status(), await sv.text()).toBe(200);
  await page.reload();
  await expect(page.getByTestId("trial-komnaty").getByTestId("komnaty-sajt")).toHaveText("Взято с сайта Этажей: характеристики — общая 87,5 м², кухня 12 м² — объявление");
});

test("−контроль: файл не из нашего сбора — поле пустое, строки «Взято с сайта» нет", async ({ page, request }) => {
  await page.setExtraHTTPHeaders({ "x-forwarded-for": ip() });
  await page.goto(`${BASE}/try?lang=ru`);
  await page.locator('input[type="file"]').setInputFiles({ name: "IMG-20261129.jpeg", mimeType: "image/jpeg", buffer: await fs.readFile(SHEET) });
  await expect(page.getByTestId("try-listing")).toHaveValue("");
  await page.getByTestId("try-listing").fill("без размеров");               // текст обязателен (TG 2725): человек пишет своё — не ссылка
  expect(await toTable(page, request, DOC)).toBe("без размеров");
  await expect(page.getByTestId("trial-komnaty").getByLabel(DOC.total.name)).toHaveValue("87,5");
  await expect(page.getByTestId("komnaty-sajt")).toHaveCount(0);
});
