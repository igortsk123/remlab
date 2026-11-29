import { promises as fs } from "node:fs";
import path from "node:path";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import postgres from "postgres";
import { TRIAL_DB, TRIAL_ETAZHI_BASE, TRIAL_ETAZHI_OWN_KEY, TRIAL_TOKEN } from "./trial-env";

// /try читает путём Этажей (T-try-etazhi-1, ADR-0498): свой сервер (TRIAL_READER=etazhi, ключ владельца) на той же тестовой базе; поддельный воркер.
// Четыре состояния для приёмки глазами — «готово» / «на правку» / «масштаб не подтверждён» / «очередь занята» — снимки 375×667 и 1280×800 при заданной
// TRY_SNIMKI (папка). Ход «в очереди → читается → проверяется → готово», переход на страницу проверки по ссылке владельца, отметка владельца в базе,
// 404 без ключа владельца. Без TEST_DATABASE_URL — пропуск. Гонять по одному (`--workers=1`): очередь общая.
test.skip(!TRIAL_DB, "нужна TEST_DATABASE_URL");
test.describe.configure({ mode: "serial" });

const BASE = TRIAL_ETAZHI_BASE;
const OWN = TRIAL_ETAZHI_OWN_KEY;
const FIXTURE = path.join(process.cwd(), "tests/fixtures/trial-result-A.json");
const PNG = Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), Buffer.alloc(4000, 7)]);
const AUTH = { Authorization: `Bearer ${TRIAL_TOKEN}` };
const VIEWS = [{ tag: "375x667", width: 375, height: 667 }, { tag: "1280x800", width: 1280, height: 800 }];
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
  await page.locator('input[type="file"]').setInputFiles({ name: "plan-E.png", mimeType: "image/png", buffer: PNG });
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
    await page.screenshot({ path: path.join(dir, `${name}-${v.tag}.png`), fullPage: true });
  }
  await page.setViewportSize({ width: 1280, height: 800 });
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
  await expect(page.getByTestId("check-verdict")).toContainText("Проверено: ответ сошёлся с листом");
  await expect(page.getByTestId("check-reader")).toContainText("снимок 20261128-0400 от 28.11.2026 04:00 · контрольная сумма cc572784…");
  await expect(page.getByTestId("check-scale")).toContainText("Масштаб подтверждён по общей площади 54,3 м²");
  await snap(page, "a-gotovo");
  await page.getByTestId("mark-build").click();
  await expect(page.getByTestId("mark-saved")).toContainText("Сохранено: можно строить");
  expect(await mark(id)).toMatchObject([{ mark: "build", comment: "", reader: "etazhi", snapshot: "20261128-0400", verdict: "ready", sheet_sha: "0123456789abcdef", synced_at: null }]);
});

test("на правку: правила сторожа бытовыми словами, комментарий владельца → в базу; передумал — главная последняя", async ({ page, request }) => {
  const { id, k } = await upload(page);
  const lease = await claim(request, id);
  await finish(request, lease, block("fix"), { status: "area", areaM2: 48, areaSrc: "text" });
  await page.waitForURL(new RegExp(`/try/${id}/check\\?o=`), { timeout: 20_000 });
  await expect(page.getByTestId("check-verdict")).toContainText("На правку: ответ расходится с листом");
  await expect(page.getByTestId("check-verdict")).toContainText("П3");
  await expect(page.getByTestId("check-verdict")).toContainText("у комнаты «Кладовая» нет входа");
  await page.getByLabel("Комментарий").fill("Кладовая слита с коридором");
  await snap(page, "b-na-pravku");
  await page.getByTestId("mark-fix").click();
  await expect(page.getByTestId("mark-saved")).toContainText("Сохранено: нужна правка — «Кладовая слита с коридором»");
  await page.getByTestId("mark-build").click();                    // передумал
  await expect(page.getByTestId("mark-saved")).toContainText("Сохранено: можно строить");
  expect((await mark(id)).map((m) => [m.mark, m.comment])).toEqual([["fix", "Кладовая слита с коридором"], ["build", ""]]);
  await page.reload();                                              // после перезагрузки — последняя
  await expect(page.getByTestId("mark-saved")).toContainText("Сохранено: можно строить");
  expect(k).toHaveLength(22);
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
  const ok = await request.get(`${BASE}/try/${id}/check?o=${OWN}`);
  expect(ok.status()).toBe(200);
  expect(await mark(id)).toHaveLength(0);
});
