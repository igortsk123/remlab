import { promises as fs } from "node:fs";
import path from "node:path";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import postgres from "postgres";
import { TRIAL_DB, TRIAL_ETAZHI_BASE, TRIAL_ETAZHI_OWN_KEY, TRIAL_TOKEN } from "./trial-env";

// /try читает путём Этажей (T-try-etazhi-1, ADR-0498): свой сервер (TRIAL_READER=etazhi, ключ владельца) на той же тестовой базе; поддельный воркер.
// Четыре состояния для приёмки глазами — «готово» / «на правку» / «масштаб не подтверждён» / «очередь занята» — снимки 375×667 и 1440×900 при заданной
// TRY_SNIMKI (папка). Ход «в очереди → читается → проверяется → готово», переход на страницу проверки по ссылке владельца, отметка владельца в базе,
// 404 без ключа владельца. Страница итога Э4 (С1, макет А): лист на весь экран, «Комментарий для обучения» → learn → загрузка, «Посмотреть в 3D» при плане. Без TEST_DATABASE_URL — пропуск. Гонять по одному (`--workers=1`): очередь общая.
test.skip(!TRIAL_DB, "нужна TEST_DATABASE_URL");
test.describe.configure({ mode: "serial" });

const BASE = TRIAL_ETAZHI_BASE;
const OWN = TRIAL_ETAZHI_OWN_KEY;
const FIXTURE = path.join(process.cwd(), "tests/fixtures/trial-result-A.json");
// лист и план Этажей для страницы итога Э4 (С1): условный лист и его plan.v1; кадр «на настоящем задании» — TRY_E4_REAL=<папка с sheet.jpg и plan-clean.json>
const REAL = process.env.TRY_E4_REAL;
const SHEET = REAL ? path.join(REAL, "sheet.jpg") : path.join(process.cwd(), "tests/fixtures/trial-ask-sheet.jpg");
const PLAN = REAL ? path.join(REAL, "plan-clean.json") : path.join(process.cwd(), "tests/fixtures/trial-plan-clean.json");
const AUTH = { Authorization: `Bearer ${TRIAL_TOKEN}` };
const VIEWS = [{ tag: "375x667", width: 375, height: 667 }, { tag: "1440x900", width: 1440, height: 900 }];
let pg: ReturnType<typeof postgres>;

test.beforeAll(async () => {
  pg = postgres(TRIAL_DB!, { max: 2, onnotice: () => undefined });
  await pg`update trial_jobs set status = 'cancelled', finished_at = now(), lease_until = null where status in ('queued', 'running')`;
});
test.afterAll(async () => { await pg?.end(); });

const ip = () => `10.9.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}`;
type Lease = { id: string; attempt: number; leaseToken: string };

/** Загрузка со ссылки владельца `/try?o=…`: ключ едет на страницу задания (UploadForm). */
async function upload(page: Page): Promise<{ id: string; k: string }> {
  await page.setExtraHTTPHeaders({ "x-forwarded-for": ip() });
  await page.goto(`${BASE}/try?lang=ru&o=${OWN}`);
  await page.locator('input[type="file"]').setInputFiles({ name: "plan-E.jpg", mimeType: "image/jpeg", buffer: await fs.readFile(SHEET) });
  await page.locator("form").getByRole("button", { name: "Загрузить план" }).click();
  await page.waitForURL(new RegExp(`/try/[A-Za-z0-9_-]{22}\\?k=[A-Za-z0-9_-]{22}&lang=ru&o=${OWN}$`), { timeout: 15_000 });
  const u = new URL(page.url());
  return { id: u.pathname.split("/").pop()!, k: u.searchParams.get("k")! };
}

async function claim(api: APIRequestContext, id: string): Promise<Lease> {
  const r = await api.post(`${BASE}/api/trial/worker/claim`, { headers: AUTH, data: { workerId: "e2e-etazhi", version: "e2e" } });
  expect(r.status()).toBe(200);
  const { job } = (await r.json()) as { job: { id: string; attempt: number; leaseToken: string } | null };
  expect(job?.id).toBe(id);
  return { id, attempt: job!.attempt, leaseToken: job!.leaseToken };
}

async function stage(api: APIRequestContext, lease: Lease, name: string) {
  expect((await api.post(`${BASE}/api/trial/worker/heartbeat`, { headers: AUTH, data: { ...lease, stage: name } })).status()).toBe(200);
}

async function snap(page: Page, name: string) {
  const dir = process.env.TRY_SNIMKI;
  if (!dir) return;
  await fs.mkdir(dir, { recursive: true });
  for (const v of VIEWS) {
    await page.setViewportSize({ width: v.width, height: v.height });
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.waitForTimeout(250);
    await page.screenshot({ path: path.join(dir, `${name}-${v.tag}.png`), fullPage: !full });
  }
  await page.setViewportSize({ width: 1440, height: 900 });
}
let full = false; // окно на весь экран (лист с увеличением, 3D) — кадр окна, не страницы

/** План Этажей задания от «воркера» (как `worker.py` после результата): `POST /api/trial/worker/<id>/plan` {id, plan}. */
async function putPlan(api: APIRequestContext, id: string) {
  const plan = JSON.parse(await fs.readFile(PLAN, "utf8")) as unknown;
  const r = await api.post(`${BASE}/api/trial/worker/${id}/plan`, { headers: AUTH, data: { id, plan } });
  expect(r.status(), await r.text()).toBe(200);
}

const block = (verdict: "ready" | "partial" | "fix" | "refused", over: Record<string, unknown> = {}) => ({
  reader: "etazhi", snapshot: { name: "20261128-0400", sha256: "cc572784ba580ec4c9a20e99148cf495d86f1b186b18126544f0f38843580ddc", date: "28.11.2026 04:00" },
  verdict, verdictText: { ready: "Все комнаты сошлись с листом", partial: "Две комнаты без проверки", fix: "У двух комнат нет входа", refused: "Лист не прочитан" }[verdict],
  rules: verdict === "fix" ? [{ code: "П3", text: "у комнаты «Кладовая» нет входа" }, { code: "П7", text: "площадь кухни не сходится с листом" }] : [],
  scale: { status: "area", lin: 0.02 }, sheetSha: "0123456789abcdef", readAt: "2026-11-28T21:00:00Z", ...over,
});

/** Результат как после plan_to_result: фикстура + блок читателя + масштаб. */
async function finish(api: APIRequestContext, lease: Lease, etazhi: unknown, scale: Record<string, unknown>) {
  const base = JSON.parse(await fs.readFile(FIXTURE, "utf8")) as Record<string, unknown>;
  const result = { ...base, scale: { ...(base.scale as object), ...scale }, etazhi };
  const r = await api.post(`${BASE}/api/trial/worker/result`, { headers: AUTH, data: { ...lease, result, spentUsd: 0.1 } });
  expect(r.status(), await r.text()).toBe(200);
}

const mark = (id: string) => pg`select mark, comment, reader, snapshot, verdict, sheet_sha, synced_at from trial_owner_marks where job_id = ${id} order by id`;

test("ход: в очереди → читается → проверяется → готово; из ссылки владельца — на страницу проверки; отметка уходит в базу", async ({ page, request }) => {
  const { id, k } = await upload(page);
  const steps = page.locator("ul");
  await expect(page.getByText("План получен")).toBeVisible();
  await expect(page.getByText("Лист читается")).toBeVisible();
  await expect(page.getByText("Ответ проверяется")).toBeVisible();
  const lease = await claim(request, id);
  await stage(request, lease, "labels");
  await expect(steps.locator("li[data-state]", { hasText: "Лист читается" })).toHaveAttribute("data-state", "run", { timeout: 15_000 });
  await stage(request, lease, "walls");
  await expect(steps.locator("li[data-state]", { hasText: "Ответ проверяется" })).toHaveAttribute("data-state", "run", { timeout: 15_000 });
  await snap(page, "hod-proveryaetsya");
  await finish(request, lease, block("ready"), { status: "area", areaM2: 54.3, areaSrc: "both" });
  await page.waitForURL(new RegExp(`/try/${id}/check\\?o=${OWN}&k=${k}$`), { timeout: 20_000 });
  // страница итога Э4 (С1): строка итога бытовыми словами, лист крупно, «пока нет»; плана ещё нет — кнопки 3D нет
  await expect(page.getByTestId("check-verdict")).toContainText("Прочитано, проверка прошла");
  await expect(page.getByTestId("check-reader")).toContainText("снимок 20261128-0400 от 28.11.2026 04:00 · контрольная сумма cc572784…");
  await expect(page.getByTestId("check-scale")).toContainText("Масштаб подтверждён по общей площади 54,3 м²");
  await expect(page.getByTestId("check-soon")).toContainText("пока нет" + "правка окон и дверей, улучшение плохих фото, ссылка Этажей");
  await expect(page.getByTestId("check-sheet")).toHaveJSProperty("complete", true);
  expect(await page.getByTestId("check-sheet").evaluate((i: HTMLImageElement) => i.naturalWidth)).toBeGreaterThan(0);
  await expect(page.getByTestId("check-3d")).toHaveCount(0);
  await expect(page.getByTestId("mark-build")).toHaveCount(0);       // макет А: вместо двух кнопок — «Комментарий для обучения»
  await snap(page, "a-gotovo");
  // лист на весь экран: увеличение и «где я» — на телефоне и на ПК (открыт заново под каждый экран); увеличенный лист в кадре
  for (const v of VIEWS) {
    await page.setViewportSize({ width: v.width, height: v.height });
    await page.getByTestId("check-sheet-open").click();
    await expect(page.getByTestId("sheet-zoom")).toBeVisible();
    const img = page.getByTestId("sheet-zoom").getByRole("img", { name: "Лист, который вы загрузили" });
    await expect(img).toBeVisible();
    await page.getByTestId("sheet-zoom-in").click();
    await page.getByTestId("sheet-zoom-in").click();
    await expect(page.getByTestId("sheet-zoom-pct")).toHaveText("225 %");
    const box = (await img.boundingBox())!;
    expect(box.x < v.width && box.y < v.height && box.x + box.width > 0 && box.y + box.height > 0, JSON.stringify(box)).toBe(true);
    expect(box.width).toBeGreaterThan(v.width);                      // увеличен шире экрана
    const dir = process.env.TRY_SNIMKI;
    if (dir) await page.screenshot({ path: path.join(dir, `a-list-uvelichen-${v.tag}.png`) });
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("sheet-zoom")).toHaveCount(0);
  }
  await page.setViewportSize({ width: 1440, height: 900 });
  // «Комментарий для обучения» → отметка learn → снова загрузка с тем же ключом владельца
  await page.getByLabel("Комментарий для обучения").fill("На кухне два окна, а прочитано одно");
  await page.getByTestId("learn-send").click();
  await page.waitForURL(new RegExp(`/try\\?lang=ru&o=${OWN}$`), { timeout: 15_000 });
  await expect(page.locator('input[type="file"]')).toHaveCount(1);
  expect(await mark(id)).toMatchObject([{ mark: "learn", comment: "На кухне два окна, а прочитано одно", reader: "etazhi", snapshot: "20261128-0400",
    verdict: "ready", sheet_sha: "0123456789abcdef", synced_at: null }]);
});

test("на правку: правила сторожа бытовыми словами, пометка «размер не сходится»; пустой комментарий не уходит", async ({ page, request }) => {
  const { id, k } = await upload(page);
  const lease = await claim(request, id);
  await finish(request, lease, block("fix"), { status: "listing", areaM2: 48, areaSrc: "text" });
  await page.waitForURL(new RegExp(`/try/${id}/check\\?o=`), { timeout: 20_000 });
  await expect(page.getByTestId("check-verdict")).toContainText("Прочитано, проверка нашла расхождения");
  await expect(page.getByTestId("check-verdict")).toContainText("П3");
  await expect(page.getByTestId("check-verdict")).toContainText("у комнаты «Кладовая» нет входа");
  await expect(page.getByTestId("check-size-note")).toContainText("Размер не сходится с вашими цифрами: общая площадь 48 м²");
  await page.getByTestId("learn-send").click();                    // пусто — не уходит, страница на месте
  await expect(page.getByTestId("owner-check").getByRole("alert")).toContainText("Напишите, что прочитано не так");
  expect(await mark(id)).toHaveLength(0);
  await page.getByLabel("Комментарий для обучения").fill("Кладовая слита с коридором");
  await snap(page, "b-na-pravku");
  await page.getByTestId("learn-send").click();
  await page.waitForURL(new RegExp(`/try\\?lang=ru&o=${OWN}$`), { timeout: 15_000 });
  expect((await mark(id)).map((m) => [m.mark, m.comment])).toEqual([["learn", "Кладовая слита с коридором"]]);
  await putPlan(request, id);                                       // план не прошёл проверку — 3D всё равно есть, с пометкой (TG 2037)
  await page.goto(`${BASE}/try/${id}/check?o=${OWN}&k=${k}`);       // вернулся — видно, что ушло
  await expect(page.getByTestId("mark-saved")).toContainText("Сохранено: комментарий для обучения — «Кладовая слита с коридором»");
  await expect(page.getByTestId("check-3d")).toBeVisible();
  await expect(page.getByTestId("check-3d-maybe")).toHaveText(/^Возможно неверно: /);
});

test("план Этажей есть → «Посмотреть в 3D» открывает его в просмотрщике; без ключа план не отдаётся", async ({ page, request }) => {
  const { id, k } = await upload(page);
  const lease = await claim(request, id);
  await finish(request, lease, block("ready"), { status: "area", areaM2: 63, areaSrc: "both" });
  await page.waitForURL(new RegExp(`/try/${id}/check\\?o=`), { timeout: 20_000 });
  await expect(page.getByTestId("check-3d")).toHaveCount(0);
  await putPlan(request, id);
  expect((await request.get(`${BASE}/api/trial/${id}/plan`)).status()).toBe(404);
  await page.goto(`${BASE}/try/${id}/check?o=${OWN}&k=${k}`);
  const btn = page.getByTestId("check-3d");
  await expect(btn).toBeVisible();
  await expect(page.getByTestId("check-3d-maybe")).toHaveCount(0);   // проверка прошла — пометки нет
  await snap(page, "d-s-planom");
  const href = (await btn.getAttribute("href"))!;
  expect(href.startsWith("/vendor/planwalk/planwalk.html?plan=")).toBe(true);
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(`${BASE}${href}`);
  await expect(page.locator("canvas").first()).toBeVisible({ timeout: 20_000 });
  await page.waitForTimeout(1500);
  full = true; await snap(page, "d-3d"); full = false;
  expect(errors).toEqual([]);
});

test("масштаб не подтверждён: честная строка, метров нет, типовой масштаб не подставлен", async ({ page, request }) => {
  const { id } = await upload(page);
  const lease = await claim(request, id);
  await finish(request, lease, block("partial", { scale: { status: "not_verified", lin: null } }), { status: "not_verified", ppm: null, areaM2: undefined, areaSrc: undefined });
  await page.waitForURL(new RegExp(`/try/${id}/check\\?o=`), { timeout: 20_000 });
  await expect(page.getByTestId("check-scale")).toContainText("Масштаб не подтверждён");
  await expect(page.getByTestId("check-scale")).toContainText("Размеры в метрах не показываем");
  await expect(page.getByTestId("check-scale")).toHaveAttribute("data-ok", "0");
  await snap(page, "v-masshtab-ne-podtverzhden");
});

test("очередь занята: потолок прогонов — «результат позже», задание ждёт и не пропадает", async ({ page, request }) => {
  const { id } = await upload(page);
  const r = await request.post(`${BASE}/api/trial/worker/claim`, {
    headers: AUTH, data: { workerId: "e2e-etazhi", version: "e2e", paused: true, pauseReason: "etazhi_queue_busy: потолок прогонов за сутки: 10 из 10" } });
  expect(r.status()).toBe(200);
  expect(((await r.json()) as { job: unknown }).job).toBeNull();
  await expect(page.getByText(/^Очередь занята, результат позже/)).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/машина занята|busy right now/i)).toHaveCount(0);
  await snap(page, "g-ochered-zanyata");
  const st = await pg`select status from trial_jobs where id = ${id}`;
  expect(st[0]!.status).toBe("queued");
  // потолок снят (воркер опросил без паузы и взял задание) — пометка пропала, ход пошёл
  const lease = await claim(request, id);
  await stage(request, lease, "labels");
  await expect(page.getByText(/^Очередь занята/)).toHaveCount(0, { timeout: 15_000 });
});

test("без ключа владельца страницы проверки и отметки нет; с чужим — тоже", async ({ page, request }) => {
  const { id, k } = await upload(page);
  const lease = await claim(request, id);
  await finish(request, lease, block("ready"), { status: "area", areaM2: 50, areaSrc: "both" });
  for (const q of ["", "?o=" + "Z".repeat(40), `?k=${k}`]) {
    const res = await request.get(`${BASE}/try/${id}/check${q}`);
    expect(res.status(), q).toBe(404);
  }
  const post = await request.post(`${BASE}/api/trial/${id}/mark`, { data: { mark: "build" } });
  expect(post.status()).toBe(404);
  for (const q of ["", "?o=" + "Z".repeat(40), `?k=${k}`]) {                // лист и план Этажей — тоже только по ключу владельца
    expect((await request.get(`${BASE}/api/trial/${id}/sheet${q}`)).status(), `sheet${q}`).toBe(404);
    expect((await request.get(`${BASE}/api/trial/${id}/plan${q}`)).status(), `plan${q}`).toBe(404);
  }
  expect((await request.get(`${BASE}/api/trial/${id}/sheet?o=${OWN}`)).status()).toBe(200);
  const ok = await request.get(`${BASE}/try/${id}/check?o=${OWN}`);
  expect(ok.status()).toBe(200);
  expect(await mark(id)).toHaveLength(0);
});
