import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import postgres from "postgres";
import { textOf } from "../lib/trial/i18n";
import { TRIAL_BASE, TRIAL_DB, TRIAL_TOKEN } from "./trial-env";

// «Спросить площади» (план try-ploshchadi-01): поддельный воркер шлёт вопрос (как после ответа читателя подписей) → на странице ожидания
// карточка нужного экрана → числа человека = пересборка «со слов человека» в базе; «Пропустить» → на результате плашка с общей площадью.
// Снимки экранов 375×667 и 1280×800 — при заданной TRY_SNIMKI (папка), для приёмки глазами. Без TEST_DATABASE_URL — пропуск.
test.skip(!TRIAL_DB, "нужна TEST_DATABASE_URL");
test.describe.configure({ mode: "serial" });

const SHEET = path.join(process.cwd(), "tests/fixtures/trial-ask-sheet.jpg");
const FIXTURE = path.join(process.cwd(), "tests/fixtures/trial-result-A.json");
const PNG = Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), Buffer.alloc(4000, 7)]);
const AUTH = { Authorization: `Bearer ${TRIAL_TOKEN}` };
const GEO = { w: 400, d: 300, title: "Гостиная", openings: [], radiators: [] };
const VIEWS = [{ tag: "375x667", width: 375, height: 667 }, { tag: "1280x800", width: 1280, height: 800 }];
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

const ip = () => `10.8.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}`;

async function upload(page: Page, lang: "en" | "ru"): Promise<{ id: string; k: string }> {
  await page.setExtraHTTPHeaders({ "x-forwarded-for": ip() });
  await page.goto(lang === "en" ? `${TRIAL_BASE}/try` : `${TRIAL_BASE}/try?lang=ru`);
  await page.locator('input[type="file"]').setInputFiles({ name: "plan-D.png", mimeType: "image/png", buffer: PNG });
  await expect(page.getByText("plan-D.png")).toBeVisible();
  await page.getByTestId("try-listing").evaluate((el, v) => { (el as HTMLInputElement).value = v; }, "без размеров");               // текст обязателен (TG 2725); без чисел — опрос площадей тот же
  await page.locator("form").getByRole("button", { name: lang === "en" ? "Build 3D" : "Построить 3D" }).click();
  await page.waitForURL(new RegExp(`/try/[A-Za-z0-9_-]{22}\\?k=[A-Za-z0-9_-]{22}&lang=${lang}$`), { timeout: 15_000 });
  const u = new URL(page.url());
  return { id: u.pathname.split("/").pop()!, k: u.searchParams.get("k")! };
}

type Lease = { id: string; attempt: number; leaseToken: string };

async function claim(api: APIRequestContext, id: string): Promise<Lease> {
  const r = await api.post(`${TRIAL_BASE}/api/trial/worker/claim`, { headers: AUTH, data: { workerId: "e2e-ask", version: "e2e" } });
  expect(r.status()).toBe(200);
  const { job } = (await r.json()) as { job: { id: string; attempt: number; leaseToken: string } | null };
  expect(job?.id).toBe(id);
  return { id, attempt: job!.attempt, leaseToken: job!.leaseToken };
}

// комнаты условного листа (tests/fixtures/trial-ask-sheet.jpg): точки — сетка 0–1000, как у читателя подписей
const ROOMS = [
  { n: 1, name: "Кухня", x: 273, y: 250 }, { n: 2, name: "Комната 1", x: 727, y: 308 }, { n: 3, name: "Ванная", x: 177, y: 667 },
  { n: 4, name: "Комната 2", x: 468, y: 731 }, { n: 5, name: "Коридор", x: 791, y: 731 },
];
const askDoc = (screen: "check" | "rooms" | "total", found: Record<number, number> = {}) => ({
  v: 1, screen, found: Object.keys(found).length, figures: Object.keys(found).length, named: screen === "total" ? 0 : ROOMS.length, cyr: true,
  rooms: screen === "total" ? [] : ROOMS.map((r) => ({ ...r, areaM2: found[r.n] ?? null })),
});

async function sendAsk(api: APIRequestContext, lease: Lease, ask: unknown) {
  const sheet = (await fs.readFile(SHEET)).toString("base64");
  const r = await api.post(`${TRIAL_BASE}/api/trial/worker/ask`, { headers: AUTH, data: { ...lease, ask, sheet } });
  expect(r.status()).toBe(200);
}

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

const rebuilds = (id: string) => pg`select kind, status, listing_text, progress from trial_rebuilds where job_id = ${id} order by created_at`;
const person = async (id: string) => JSON.parse((await rebuilds(id))[0]!.listing_text as string) as { total: number | null; rooms: { x: number; y: number; m2: number }[]; doubtful: boolean };

async function ready(page: Page, request: APIRequestContext, lang: "en" | "ru", screen: "check" | "rooms" | "total", found: Record<number, number> = {}) {
  const { id, k } = await upload(page, lang);
  const lease = await claim(request, id);
  const hb = await request.post(`${TRIAL_BASE}/api/trial/worker/heartbeat`, { headers: AUTH, data: { ...lease, stage: "labels" } });
  expect(hb.status()).toBe(200);
  await sendAsk(request, lease, askDoc(screen, found));
  await expect(page.getByTestId(`trial-ask-${screen}`)).toBeVisible({ timeout: 15_000 });
  return { id, k, lease };
}

for (const lang of ["ru", "en"] as const) {
  const T = textOf(lang).areas;

  test(`${lang}: названия есть, цифр нет → «${T.roomsTitle}»; числа → пересборка «со слов человека»`, async ({ page, request }) => {
    const { id } = await ready(page, request, lang, "rooms");
    await expect(page.getByRole("heading", { name: T.roomsTitle })).toBeVisible();
    await expect(page.getByTestId("trial-ask-rooms").locator("label")).toHaveCount(ROOMS.length + 1);   // 5 комнат с названием + общая
    await expect(page.getByTestId("trial-ask-rooms").locator("img")).toBeVisible();
    await snap(page, `${lang}-b-rooms`);
    await page.getByLabel("1. Кухня").fill("9,5");
    await page.getByLabel("4. Комната 2").fill("14");
    await page.locator("#ar-total").fill("52");
    await page.getByTestId("trial-areas").getByRole("button", { name: T.next }).click();
    await expect(page.getByTestId("trial-ask-rooms")).toHaveCount(0, { timeout: 10_000 });
    const rows = await rebuilds(id);
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ kind: "listing", progress: { source: "person" } });
    expect(await person(id)).toEqual({ v: 1, total: 52, rooms: [{ x: 273, y: 250, m2: 9.5 }, { x: 468, y: 731, m2: 14 }], doubtful: false });
  });
}

test("ru: «Проверьте и допишите» — найденные подставлены «с плана»; число поправлено — уходит поправленное", async ({ page, request }) => {
  const T = textOf("ru").areas;
  const { id } = await ready(page, request, "ru", "check", { 1: 6, 3: 2.7 });
  await expect(page.getByRole("heading", { name: T.checkTitle })).toBeVisible();
  await expect(page.getByLabel("1. Кухня")).toHaveValue("6,0");                  // как в макете: «6,0»
  await expect(page.getByLabel("3. Ванная")).toHaveValue("2,7");
  await expect(page.getByText(T.fromPlan)).toHaveCount(2);
  await snap(page, "ru-a-check");
  await page.getByLabel("1. Кухня").fill("7");
  await page.getByTestId("trial-areas").getByRole("button", { name: T.next }).click();
  await expect(page.getByTestId("trial-ask-check")).toHaveCount(0, { timeout: 10_000 });
  expect((await person(id)).rooms).toEqual([{ x: 273, y: 250, m2: 7 }]);                    // не тронутое («с плана») не уходит — оно и так листовое
});

test("ru: ни названий ни цифр → «Укажите общую площадь», одно поле", async ({ page, request }) => {
  const T = textOf("ru").areas;
  const { id } = await ready(page, request, "ru", "total");
  await expect(page.getByRole("heading", { name: T.totalTitle })).toBeVisible();
  await expect(page.getByTestId("trial-ask-total").locator("input")).toHaveCount(1);
  await expect(page.getByTestId("trial-ask-total").locator("img")).toBeVisible();
  await snap(page, "ru-v-total");
  await page.locator("#ar-total").fill("48,5");
  await page.getByTestId("trial-areas").getByRole("button", { name: T.next }).click();
  await expect(page.getByTestId("trial-ask-total")).toHaveCount(0, { timeout: 10_000 });
  expect(await person(id)).toMatchObject({ total: 48.5, rooms: [], doubtful: false });
});

test("ru: сумма комнат больше общей → «Проверьте цифры» с подтверждением; подтвердил — принято сомнительным", async ({ page, request }) => {
  const T = textOf("ru").areas;
  const { id } = await ready(page, request, "ru", "rooms");
  await page.getByLabel("1. Кухня").fill("12");
  await page.getByLabel("2. Комната 1").fill("15");
  await page.locator("#ar-total").fill("20");
  await page.getByTestId("trial-areas").getByRole("button", { name: T.next }).click();
  const warn = page.getByTestId("trial-areas-verify");
  await expect(warn).toContainText(T.verifySum);
  expect(await rebuilds(id)).toHaveLength(0);                                                // пока человек не подтвердил — ничего не ушло
  await snap(page, "ru-g-verify");
  await page.getByRole("button", { name: T.verifyConfirm }).click();
  await expect(page.getByTestId("trial-ask-rooms")).toHaveCount(0, { timeout: 10_000 });
  expect(await person(id)).toMatchObject({ total: 20, doubtful: true });
});

test("ru: «Пропустить» → результат без площадей → плашка с общей площадью → «Уточнить» → пересборка", async ({ page, request }) => {
  const T = textOf("ru").areas;
  const { id, lease } = await ready(page, request, "ru", "rooms");
  await page.getByTestId("trial-areas").getByRole("button", { name: T.skip }).click();
  await expect(page.getByTestId("trial-ask-rooms")).toHaveCount(0, { timeout: 10_000 });
  expect(await rebuilds(id)).toHaveLength(0);
  const bundle = JSON.stringify({
    trial: { job_id: id, scale: "not_verified" }, room: GEO, rooms_geo: { living: GEO },
    apartment_rooms: [{ id: "living", furniture_state: "awaiting_check", furniture_text: "Size may be approximate." }],
    variants: [{ id: "trial-living", room_id: "living", style: "scandi", items: [], pending: false, furniture_state: "awaiting_check" }],
    feeds: {}, rules: {}, quiz: { questions: [{ id: "style" }] },
  });
  const pub = await request.post(`${TRIAL_BASE}/api/trial/worker/bundle`, {
    headers: AUTH, data: { ...lease, bundle, sha256: createHash("sha256").update(bundle).digest("hex") },
  });
  expect(pub.status()).toBe(200);
  const result = JSON.parse(await fs.readFile(FIXTURE, "utf8")) as { scale: Record<string, unknown> };
  result.scale = { status: "not_verified", ppm: null, inliers: 0, n: 0 };
  const fin = await request.post(`${TRIAL_BASE}/api/trial/worker/result`, { headers: AUTH, data: { ...lease, result, spentUsd: 0.04 } });
  expect(fin.status()).toBe(200);
  const plate = page.getByTestId("trial-areas-plate");
  await expect(plate).toBeVisible({ timeout: 10_000 });
  await expect(plate).toContainText(T.plateTitle);
  await expect(page.getByTestId("trial-sizes")).toHaveCount(0);                              // вместо окошка «напишите размеры словами»
  await page.waitForTimeout(3500);                                                           // дольше паузы автоперехода: в тур не уводим
  expect(new URL(page.url()).pathname).toBe(`/try/${id}`);
  await snap(page, "ru-g-plate");
  await plate.getByLabel(T.plateField).fill("45");
  await plate.getByRole("button", { name: T.plateSend }).click();
  await expect.poll(async () => (await rebuilds(id)).length, { timeout: 10_000 }).toBe(1);
  expect(await person(id)).toMatchObject({ total: 45, rooms: [] });
});
