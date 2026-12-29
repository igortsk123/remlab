import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import postgres from "postgres";
import { TRIAL_BASE, TRIAL_DB, TRIAL_TOKEN } from "./trial-env";

// Проба для агентов (agent-trial-01, T-C; agent-trial-08 — серый тур снят, два языка): загрузка → задание в базе →
// поддельный воркер (ручки `/api/trial/worker/*` с тестовым токеном) двигает шаги и отдаёт результат по фикстуре → «готово»
// и переход в тур `/try/<id>/tour/?lang=…` (сам тур — другая ветка, здесь проверяем адрес). Плюс тексты: ошибка задания,
// «машина занята», масштаб не подтверждён, RU/EN и выбор языка. Отдельный сервер приложения на ТЕСТОВОЙ базе
// (`playwright.config.ts`, TEST_DATABASE_URL — как у юнит-тестов в CI); без неё пропускается.
test.skip(!TRIAL_DB, "нужна TEST_DATABASE_URL");
test.describe.configure({ mode: "serial" }); // воркер в тесте берёт задание из общей очереди — по одному

const FIXTURE = path.join(process.cwd(), "tests/fixtures/trial-result-A.json");
const PNG = Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), Buffer.alloc(4000, 7)]);
const AUTH = { Authorization: `Bearer ${TRIAL_TOKEN}` };
const GEO = { w: 400, d: 300, title: "Гостиная", openings: [], radiators: [] }; // комната версии данных v1 (Р2-текст)
let pg: ReturnType<typeof postgres>;

test.beforeAll(async () => {
  pg = postgres(TRIAL_DB!, { max: 2, onnotice: () => undefined });
  const dir = path.join(process.cwd(), "db/init");
  await pg.begin(async (tx) => {
    await tx`select pg_advisory_xact_lock(2026110999)`; // тот же замок, что у tests/unit/trial-claim.test.ts
    for (const f of (await fs.readdir(dir)).filter((n) => /^\d{3}-.*\.sql$/.test(n)).sort()) {
      await tx.unsafe(await fs.readFile(path.join(dir, f), "utf8"));
    }
  });
  // хвосты прошлых прогонов не должны попасть воркеру теста раньше своего задания
  await pg`update trial_jobs set status = 'cancelled', finished_at = now(), lease_until = null where status in ('queued', 'running')`;
});
test.afterAll(async () => { await pg?.end(); });

/** Свой адрес на тест: лимит загрузок (3 за 10 мин с адреса) не копится между тестами и повторами. */
const ip = () => `10.9.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}`;
const UP = {
  en: { h1: "Your floor plan in 3D in minutes", button: "Build 3D" },
  ru: { h1: "Ваш план в 3D за минуты", button: "Построить 3D" },
};
/** Поля площади на экране нет (владелец TG 5804): текст к плану кладём в скрытое поле `listing` — как это делает имя файла Этажей. Тесты, которым нужны
 *  размеры или «текст без чисел» (ветки «размеров нет» те же), задают их так же. */
const BEZ_RAZMEROV = "без размеров";
/** Скрытое поле `listing` формы /try (на экране его нет): значение — как если бы его вписало имя файла. */
export const setListing = (page: Page, v: string) =>
  page.getByTestId("try-listing").evaluate((el, x) => { (el as HTMLInputElement).value = x; }, v);
async function upload(page: Page, listing = "Lounge 3.77 x 4.20 m", lang: "en" | "ru" = "en"): Promise<string> {
  const t = UP[lang];
  await page.setExtraHTTPHeaders({ "x-forwarded-for": ip() });
  await page.goto(lang === "en" ? `${TRIAL_BASE}/try` : `${TRIAL_BASE}/try?lang=ru`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(t.h1);
  await page.locator('input[type="file"]').setInputFiles({ name: "plan-D.png", mimeType: "image/png", buffer: PNG });
  await expect(page.getByText("plan-D.png")).toBeVisible();
  await expect(page.getByLabel(/room sizes|размеры комнат/i)).toHaveCount(0); // многострочного поля размеров нет
  await setListing(page, listing);
  await page.locator("form").getByRole("button", { name: t.button }).click();
  await page.waitForURL(new RegExp(`/try/[A-Za-z0-9_-]{22}\\?k=[A-Za-z0-9_-]{22}&lang=${lang}$`), { timeout: 15_000 }); // язык и ключ агента (Р1) идут дальше
  return new URL(page.url()).pathname.split("/").pop()!;
}

async function claim(api: APIRequestContext, id: string) {
  const r = await api.post(`${TRIAL_BASE}/api/trial/worker/claim`, { headers: AUTH, data: { workerId: "e2e-worker", version: "e2e" } });
  expect(r.status()).toBe(200);
  const { job } = (await r.json()) as { job: { id: string; attempt: number; leaseToken: string } | null };
  expect(job?.id).toBe(id);
  return { id, attempt: job!.attempt, leaseToken: job!.leaseToken };
}

const stepState = (page: Page, title: string) => page.getByRole("list", { name: "Progress" }).locator("li", { hasText: title });

async function finish(api: APIRequestContext, lease: { id: string; attempt: number; leaseToken: string }, result: unknown) {
  const r = await api.post(`${TRIAL_BASE}/api/trial/worker/result`, { headers: AUTH, data: { ...lease, result, spentUsd: 0.04 } });
  expect(r.status()).toBe(200);
}

/** Версия данных страницы, как её шлёт конвейер до `result` (без неё тура нет, T-20261110-07). `state` — исход комнаты. */
async function publish(api: APIRequestContext, lease: { id: string; attempt: number; leaseToken: string }, state = "pending",
  scale = "not_verified") {
  const bundle = JSON.stringify({
    trial: { job_id: lease.id, scale }, room: GEO, rooms_geo: { living: GEO },
    apartment_rooms: [{ id: "living", furniture_state: state, furniture_text: state === "pending" ? null : "Size may be approximate." }],
    variants: [{ id: "trial-living", room_id: "living", style: "scandi", items: [], pending: state === "pending", furniture_state: state }],
    feeds: {}, rules: {}, quiz: { questions: [{ id: "style" }] },
  });
  const pub = await api.post(`${TRIAL_BASE}/api/trial/worker/bundle`, {
    headers: AUTH, data: { ...lease, bundle, sha256: createHash("sha256").update(bundle).digest("hex") },
  });
  expect(pub.status()).toBe(200);
  expect(((await pub.json()) as { warning?: string }).warning).toBeUndefined(); // страница тура закреплена (DEMO_DIR — заглушка витрины)
}

// Next срезает косую в конце (`/tour/` → `/tour`); страница тура возвращает её сама (ветка worktree-demo-template, `injectTour`)
const tourUrl = (id: string, lang: string) => new RegExp(`/try/${id}/tour/?\\?lang=${lang}&k=[A-Za-z0-9_-]{22}(&vkladka=plan)?(&staryj=1)?(#plan)?$`);
// ссылка «Посмотреть планировку» у агента несёт его ключ правки (`tourHref`, Р1); без косой перед `?` — без перехода 308 (T-20261111-23)
const tourHrefRe = (id: string, lang: string) => new RegExp(`^/try/${id}/tour\\?lang=${lang}&k=[A-Za-z0-9_-]{22}&vkladka=plan&staryj=1#plan$`); // сразу вкладка «Планировка»

test("загрузка → задание в базе → шаги → готово → переход в тур", async ({ page, request }) => {
  const id = await upload(page);
  const [row] = await pg`select status, listing_text, input_mime, input_path from trial_jobs where id = ${id}`;
  expect(row).toMatchObject({ status: "queued", listing_text: "Lounge 3.77 x 4.20 m", input_mime: "image/png" });
  expect(row!.input_path).toMatch(new RegExp(`^${id}\\.png$`));
  await expect(page.getByTestId("trial-wait").getByText("Getting your tour ready")).toBeVisible();
  await expect(stepState(page, "Plan received")).toHaveAttribute("data-state", "done");
  await expect(stepState(page, "Plan received")).toContainText("plan-D.png"); // имя файла, как в образце лендинга
  await expect(stepState(page, "Rooms and sizes read")).toHaveAttribute("data-state", "next"); // в очереди не крутится

  const lease = await claim(request, id);
  for (const stage of ["raster", "labels", "walls"] as const) {
    const r = await request.post(`${TRIAL_BASE}/api/trial/worker/heartbeat`, { headers: AUTH, data: { ...lease, stage } });
    expect(r.status()).toBe(200);
  }
  await expect(stepState(page, "3D ready")).toHaveAttribute("data-state", "run");
  await expect(stepState(page, "Rooms and sizes read")).toHaveAttribute("data-state", "done");
  await expect(page.getByTestId("trial-wait").getByLabel("System working time")).toHaveText(/^\d\d:\d\d$/);

  await publish(request, lease, "pending", "listing"); // масштаб подтверждён — окошка размеров нет, переход сам
  await finish(request, lease, JSON.parse(await fs.readFile(FIXTURE, "utf8")));
  await expect(page.getByText("Scale not verified.")).toHaveCount(0);
  await expect(page.getByText("Your 3D is ready")).toHaveCount(0); // экрана «3D готово» нет (TG 6643): сразу переход
  await expect(page.getByRole("link", { name: "View floor plan" })).toHaveCount(0); // кнопка — только запасная, через 2,5 с
  await expect(page.getByTestId("grey-tour")).toHaveCount(0); // серого тура больше нет
  await page.waitForURL(tourUrl(id, "en"), { timeout: 10_000 }); // сам, без нажатия
  await expect(page.locator("body[data-e2e-tour]")).toBeAttached(); // тур открылся сразу экраном проверки (staryj=1, без оболочки нового дизайна; TG 7856): закреплённая копия витрины (заглушка DEMO_DIR)
  expect((await pg`select status from trial_jobs where id = ${id}`)[0]!.status).toBe("done");
});

// T-20261218-agent-put: переключатель языка и новая вкладка не должны терять ключ агента — иначе по готовности его уводит в тур без `k` («Ссылка не активирована»)
test("агент: «Русский» на странице задания и ссылка без ?k= в том же браузере — тур открывается с ключом, чужой браузер видит заглушку", async ({ page, request, browser }) => {
  const id = await upload(page, "Lounge 3.77 x 4.20 m", "en");
  const k = new URL(page.url()).searchParams.get("k")!;
  await page.getByTestId("trial-lang").getByRole("link", { name: "Русский" }).click();
  await page.waitForURL(new RegExp(`/try/${id}\\?(lang=ru&k=${k}|k=${k}&lang=ru)$`), { timeout: 10_000 }); // ключ не потерян
  const tab = await page.context().newPage(); // «новое окно» того же браузера: ссылка скопирована без хвоста, ключ — из хранилища
  await tab.goto(`${TRIAL_BASE}/try/${id}?lang=ru`);
  const lease = await claim(request, id);
  await publish(request, lease, "pending", "listing");
  await finish(request, lease, JSON.parse(await fs.readFile(FIXTURE, "utf8")));
  await tab.waitForURL(tourUrl(id, "ru"), { timeout: 10_000 });
  await page.waitForURL(tourUrl(id, "ru"), { timeout: 10_000 });
  const stranger = await browser.newContext(); // другой браузер: ключа нет нигде — страница покупателя, без тура агента
  const sp = await stranger.newPage();
  await sp.goto(`${TRIAL_BASE}/try/${id}/tour?lang=ru&vkladka=plan`);
  await expect(sp.getByText("Ссылка не активирована")).toBeVisible();
  await stranger.close();
});

// Р2-текст (T-20261109-33): размеров нет — у агента окошко «напишите размеры», в тур сам не уводим; текст принимается и после `done`
test("масштаб не подтверждён → окошко «размеры словами», без автоперехода; текст принят, в статусе его нет", async ({ page, request }) => {
  const id = await upload(page, BEZ_RAZMEROV);
  const lease = await claim(request, id);
  const result = JSON.parse(await fs.readFile(FIXTURE, "utf8")) as { scale: Record<string, unknown> };
  result.scale = { status: "not_verified", ppm: null, inliers: 0, n: 0 };
  await publish(request, lease, "awaiting_check");
  await finish(request, lease, result);
  const box = page.getByTestId("trial-sizes");
  await expect(box.getByText("We couldn't find the room sizes")).toBeVisible({ timeout: 10_000 });
  await expect(page.getByText("Scale not verified.")).toHaveCount(0); // окошко говорит то же своими словами
  await page.waitForTimeout(3500); // дольше паузы автоперехода (2,5 с)
  expect(new URL(page.url()).pathname).toBe(`/try/${id}`);
  await box.getByLabel("Room sizes").fill("Lounge 4.2 x 3.8 m, bedroom 3 x 3 m");
  await box.getByRole("button", { name: "Send sizes" }).click();
  await expect(box.getByTestId("trial-sizes-state")).toHaveText("Applying your sizes…"); // задание уже done — ждёт воркер
  const [rb] = await pg`select kind, status, listing_text from trial_rebuilds where job_id = ${id}`;
  expect(rb).toMatchObject({ kind: "listing", status: "queued", listing_text: "Lounge 4.2 x 3.8 m, bedroom 3 x 3 m" });
  const st = await (await request.get(`${TRIAL_BASE}/api/trial/${id}`)).text();
  expect(st).toContain('"listing":"applying"');
  expect(st).not.toContain("Lounge 4.2");
  await page.getByTestId("trial-done").getByRole("link", { name: "View floor plan" }).click();
  await page.waitForURL(tourUrl(id, "en"), { timeout: 10_000 });
  await pg`update trial_rebuilds set status = 'failed', listing_text = null where job_id = ${id}`; // воркера листинга в e2e нет
});

test("текст на v1, пока задание идёт: «принято, применим после сборки» → после done «применяем»", async ({ page, request }) => {
  const id = await upload(page, BEZ_RAZMEROV);
  const lease = await claim(request, id);
  await publish(request, lease);
  const box = page.getByTestId("trial-sizes");
  await expect(box.getByText("We couldn't find the room sizes")).toBeVisible({ timeout: 10_000 });
  await box.getByLabel("Room sizes").fill("living room 4.2 x 3.8");
  await box.getByRole("button", { name: "Send sizes" }).click();
  await expect(box.getByTestId("trial-sizes-state")).toHaveText("Got it. We'll apply the sizes once the plan is built.");
  expect((await pg`select status from trial_jobs where id = ${id}`)[0]!.status).toBe("running");
  await finish(request, lease, JSON.parse(await fs.readFile(FIXTURE, "utf8")));
  await expect(box.getByTestId("trial-sizes-state")).toHaveText("Applying your sizes…", { timeout: 10_000 });
  await pg`update trial_rebuilds set status = 'failed', listing_text = null where job_id = ${id}`;
});

test("по-русски: форма → ожидание → готово → тур на русском", async ({ page, request }) => {
  const id = await upload(page, "Гостиная 3,77 × 4,20 м", "ru");
  await expect(page.locator('[lang="ru"]').first()).toBeAttached();
  const wait = page.getByTestId("trial-wait");
  await expect(wait.getByText("Готовим ваш тур")).toBeVisible();
  await expect(wait.getByLabel("Время работы системы")).toHaveText(/^\d\d:\d\d$/);
  const step = (title: string) => page.getByRole("list", { name: "Ход работы" }).locator("li", { hasText: title });
  await expect(step("План получен")).toHaveAttribute("data-state", "done");
  await expect(page.getByText("Ждать здесь не обязательно")).toBeVisible();
  const lease = await claim(request, id);
  const r = await request.post(`${TRIAL_BASE}/api/trial/worker/heartbeat`, { headers: AUTH, data: { ...lease, stage: "walls" } });
  expect(r.status()).toBe(200);
  await expect(step("3D готово")).toHaveAttribute("data-state", "run");
  const result = JSON.parse(await fs.readFile(FIXTURE, "utf8")) as { scale: Record<string, unknown> };
  result.scale = { status: "not_verified", ppm: null, inliers: 0, n: 0 };
  await publish(request, lease, "awaiting_check");
  await finish(request, lease, result);
  const done = page.getByTestId("trial-done");
  await expect(done.getByRole("heading", { name: "3D готово" })).toBeVisible({ timeout: 10_000 });
  await expect(done.getByTestId("trial-sizes").getByText("Не нашли размеры комнат")).toBeVisible(); // Р2-текст: окошко агенту
  await expect(done.getByLabel("Размеры комнат")).toHaveAttribute("placeholder", /гостиная 4,8 на 3,6/);
  await expect(done.getByRole("button", { name: "Отправить размеры" })).toBeDisabled(); // пустой текст не отправить
  await expect(done.getByRole("link", { name: "Посмотреть планировку" })).toHaveAttribute("href", tourHrefRe(id, "ru"));
  await done.getByRole("link", { name: "Посмотреть планировку" }).click();
  await page.waitForURL(tourUrl(id, "ru"), { timeout: 10_000 });
});

test("задание не удалось → понятный текст и путь назад", async ({ page, request }) => {
  const id = await upload(page);
  const lease = await claim(request, id);
  const r = await request.post(`${TRIAL_BASE}/api/trial/worker/fail`, {
    headers: AUTH, data: { ...lease, code: "no_plan", retryable: false, detail: "e2e: no walls found" },
  });
  expect(r.status()).toBe(200);
  await expect(page.getByRole("heading", { name: "We couldn't build this tour" })).toBeVisible({ timeout: 10_000 });
  await expect(page.getByText(/couldn't find a floor plan in this file/)).toBeVisible();
  await expect(page.getByText("e2e: no walls found")).toHaveCount(0); // подробности — только в базе
  await expect(page.getByRole("main").getByRole("link", { name: "Upload a floor plan" })).toHaveAttribute("href", "/try?lang=en");
});

// T-20261130-chtenie-10min (владелец TG 2561): чтение агентом не уложилось в 10 мин — отказ сразу, без второй попытки; человек загружает снова
test("чтение не уложилось в 10 минут → отказ без повтора, текст и кнопка «Загрузить план»", async ({ page, request }) => {
  const id = await upload(page, BEZ_RAZMEROV, "ru");
  const lease = await claim(request, id);
  const r = await request.post(`${TRIAL_BASE}/api/trial/worker/fail`, {
    headers: AUTH, data: { ...lease, code: "read_timeout", retryable: false, detail: "etazhi: агент: срок 600 с вышел, остановлен (pid 1)" },
  });
  expect(r.status()).toBe(200);
  expect((await r.json()).status).toBe("failed");                       // не в очередь: попытки на автоповтор не тратятся
  await expect(page.getByText("Чтение не уложилось в 10 минут. Загрузите план ещё раз.")).toBeVisible({ timeout: 10_000 });
  await expect(page.getByText(/срок 600 с/)).toHaveCount(0);            // подробности — только в базе
  await expect(page.getByRole("main").getByRole("link", { name: "Загрузить план" })).toHaveAttribute("href", "/try?lang=ru");
  const [row] = await pg`select status, error_code from trial_jobs where id = ${id}`;
  expect(row).toEqual({ status: "failed", error_code: "read_timeout" });
});

// T-20261110-07: тур без версии данных не открывался никогда — агент видел белую страницу «not ready»
test("серый тур: пока версии нет — тур «готовится»; версия «только стены» → тур открывается", async ({ page, request }) => {
  const id = await upload(page, BEZ_RAZMEROV, "ru");
  const lease = await claim(request, id);
  const k = new URL(page.url()).searchParams.get("k")!;
  const tour = `${TRIAL_BASE}/try/${id}/tour/?lang=ru&k=${k}`;
  const early = await request.get(tour);
  expect(early.status()).toBe(404);
  expect(await early.text()).toContain("Тур ещё готовится");
  await publish(request, lease, "awaiting_check");                         // как у плана без гостиной: комната ждёт проверки
  await finish(request, lease, JSON.parse(await fs.readFile(FIXTURE, "utf8")));
  await expect(page.getByTestId("trial-done").getByRole("link", { name: "Посмотреть планировку" })).toBeVisible({ timeout: 10_000 });
  // новый дизайн (TG 3283): оболочка по кадру, прежняя страница тура — внутри неё
  await page.goto(tour);
  await expect(page.frameLocator("#d3").locator("body[data-e2e-tour]")).toBeAttached();
  await page.goto(`${tour}&staryj=1`);
  await expect(page.locator("body[data-e2e-tour]")).toBeAttached();
  // данные: страница агента — по cookie-пропуску (закреплённая страница грузит их без ключа); чужой запрос без ключа — 403 (T-20261112-40)
  expect((await page.request.get(`${TRIAL_BASE}/try/${id}/tour/demo-data.json`)).status()).toBe(200);
  expect((await request.get(`${TRIAL_BASE}/try/${id}/tour/demo-data.json`)).status()).toBe(403);
});

// T-20261112-40 (план trial-buyer-gate-01, владелец 12.11 TG 1778–1780): ссылка покупателя не работает, пока агент не подтвердил планировку
test("ссылка покупателя: до «Подтвердить планировку» — «Ссылка не активирована», данных нет; после — тот же адрес открывает тур",
  async ({ page, browser, request }) => {
    const id = await upload(page, BEZ_RAZMEROV, "ru");
    const k = new URL(page.url()).searchParams.get("k")!;
    const lease = await claim(request, id);
    await publish(request, lease, "awaiting_check");
    await finish(request, lease, JSON.parse(await fs.readFile(FIXTURE, "utf8")));
    const buyerUrl = `${TRIAL_BASE}/try/${id}/tour/?quiz=1&lang=ru`;
    const buyer = await browser.newContext();                       // покупатель — свой браузер, без cookie агента
    const bp = await buyer.newPage();
    const r0 = await bp.goto(buyerUrl);
    expect(r0?.status()).toBe(403);
    await expect(bp.getByRole("heading", { name: "Ссылка не активирована, обратитесь к вашему менеджеру" })).toBeVisible();
    await expect(bp.locator("body[data-e2e-tour]")).toHaveCount(0);
    for (const p of ["demo-data.json", ""]) expect((await request.get(`${TRIAL_BASE}/try/${id}/tour/${p}`)).status()).toBe(403);
    expect((await request.get(`${TRIAL_BASE}/api/trial/${id}/result`)).status()).toBe(403);
    expect((await request.get(`${TRIAL_BASE}/api/trial/${id}/bundle`)).status()).toBe(403);
    const en = await request.get(`${TRIAL_BASE}/try/${id}/tour/?lang=en`);
    expect(await en.text()).toContain("This link isn’t active yet — please contact your agent");
    // агент по своей ссылке — тур; в ТОМ ЖЕ браузере ссылка покупателя — по-прежнему заглушка (cookie открывает только данные)
    await page.goto(`${TRIAL_BASE}/try/${id}/tour/?lang=ru&k=${k}`);
    await expect(page.frameLocator("#d3").locator("body[data-e2e-tour]")).toBeAttached();
    expect((await page.request.get(`${TRIAL_BASE}/try/${id}/tour/demo-data.json`)).status()).toBe(200);
    expect((await page.goto(buyerUrl))?.status()).toBe(403);
    // «Подтвердить планировку» агентом
    const ver = ((await (await request.get(`${TRIAL_BASE}/try/${id}/tour/version.json`)).json()) as { bundle: number }).bundle;
    const c = await request.post(`${TRIAL_BASE}/api/trial/${id}/confirm`,
      { data: { k, request_id: `e2e-gate-${id.slice(0, 8)}`, base_version: ver, rooms_ok: [] } });
    expect(c.status()).toBe(202);
    const r1 = await bp.goto(buyerUrl);
    expect(r1?.status()).toBe(200);
    await expect(bp.frameLocator("#d3").locator("body[data-e2e-tour]")).toBeAttached();
    expect((await request.get(`${TRIAL_BASE}/try/${id}/tour/demo-data.json`)).status()).toBe(200);
    expect((await request.get(`${TRIAL_BASE}/api/trial/${id}/result`)).status()).toBe(200);
    await buyer.close();
    await pg`update trial_rebuilds set status = 'failed' where job_id = ${id} and status in ('queued', 'running')`; // воркера пересборки в e2e нет
  });

test("задание закрыто без версии данных → «не получилось собрать тур» без перехода; адрес тура — страница, не «not ready»", async ({ page, request }) => {
  const id = await upload(page);
  const lease = await claim(request, id);
  await finish(request, lease, JSON.parse(await fs.readFile(FIXTURE, "utf8")));
  await expect(page.getByRole("heading", { name: "We couldn't build this tour" })).toBeVisible({ timeout: 10_000 });
  await expect(page.getByText(/couldn't build a 3D tour from this plan/)).toBeVisible();
  await page.waitForTimeout(3500); // дольше паузы автоперехода (2,5 с)
  expect(new URL(page.url()).pathname).toBe(`/try/${id}`);
  await expect(page.getByRole("main").getByRole("link", { name: "Upload a floor plan" })).toHaveAttribute("href", "/try?lang=en");
  const k = new URL(page.url()).searchParams.get("k")!;
  // покупателю тур не подтверждён — «не активирована» (T-20261112-40); агенту по ключу — «не получилось собрать»
  expect((await request.get(`${TRIAL_BASE}/try/${id}/tour/?lang=en`)).status()).toBe(403);
  const r = await page.goto(`${TRIAL_BASE}/try/${id}/tour/?lang=en&k=${k}`);
  expect(r?.status()).toBe(404);
  await expect(page.getByRole("heading", { name: "We couldn't build this tour" })).toBeVisible();
  await expect(page.getByText("not ready")).toHaveCount(0);
  await page.getByRole("link", { name: "Upload page" }).click();
  await page.waitForURL(new RegExp(`/try/${id}\\?k=${k}&lang=en$`));       // ключ агента едет обратно на страницу задания
  const miss = await request.get(`${TRIAL_BASE}/try/${"Z".repeat(22)}/tour/?lang=ru`);
  expect(miss.status()).toBe(404);
  expect(await miss.text()).toContain("Эта ссылка больше не действует");   // Z177-n40: та же страница, что у снятого тура партнёра
});

test("машина не на связи → «busy right now», задание ждёт", async ({ page }) => {
  await pg`update trial_workers set last_seen = now() - interval '1 hour'`;
  const id = await upload(page);
  await expect(page.getByText(/Our 3D machine is busy right now/)).toBeVisible({ timeout: 10_000 });
  await expect(stepState(page, "Rooms and sizes read")).toHaveAttribute("data-state", "next");
  await pg`update trial_jobs set status = 'cancelled', finished_at = now() where id = ${id}`;
});

// Экран /try — макет «просто» (владелец TG 5804, 16.12.2026): заголовок, фраза, загрузка, «Построить 3D», пример, «Как это работает».
// Одна необязательная строка «Общая площадь квартиры» под загрузкой (владелец TG 5917), без длинного лендинга, без длинного тире; на телефоне и на ПК — без прокрутки.
for (const lang of ["en", "ru"] as const) {
  test(`экран /try: один экран без прокрутки, одна строка площади, без длинного тире (${lang})`, async ({ page }) => {
    const url = lang === "en" ? `${TRIAL_BASE}/try` : `${TRIAL_BASE}/try?lang=ru`;
    for (const vp of [{ width: 375, height: 667 }, { width: 1280, height: 800 }]) {
      await page.setViewportSize(vp);
      await page.goto(url);
      await expect(page.getByRole("heading", { level: 1 })).toHaveText(UP[lang].h1);
      await expect(page.locator("textarea")).toHaveCount(0);                                  // многострочного поля нет
      const area = page.getByTestId("try-area");                                              // одна строка площади, видна и влезает в экран
      await expect(area).toBeVisible();
      await expect(area).toHaveAttribute("placeholder", lang === "en" ? "Total flat area · optional" : "Общая площадь квартиры · необязательно");
      const box = (await area.boundingBox())!;
      expect(box.x + box.width, `${vp.width}×${vp.height}: поле шире экрана`).toBeLessThanOrEqual(vp.width);
      expect(box.height, "поле — одна строка").toBeLessThan(60);
      await expect(page.getByTestId("try-listing")).toHaveAttribute("type", "hidden");        // только для ссылки из имени файла
      for (const id of ["#how", "#faq", "#example", "#waiting"]) await expect(page.locator(id)).toHaveCount(0); // длинного лендинга нет
      const scroll = await page.evaluate(() => ({ h: document.documentElement.scrollHeight, w: window.innerHeight }));
      expect(scroll.h, `${vp.width}×${vp.height}: страница выше экрана`).toBeLessThanOrEqual(scroll.w);
      expect(await page.locator("body").innerText(), "длинное тире на экране").not.toContain("—");
    }
    await page.getByTestId("try-how").getByText(lang === "en" ? "How it works" : "Как это работает").click(); // «Как это работает» раскрывается
    await expect(page.getByTestId("try-how").getByRole("listitem")).toHaveCount(4);
    await expect(page.getByTestId("try-example")).toHaveAttribute("href", `/demo/?lang=${lang}&quiz=0`);
    await page.locator("form").getByRole("button", { name: UP[lang].button }).click();         // без файла — подсказка, не запрос
    await expect(page.locator("form").getByRole("alert")).toHaveText(lang === "en" ? "Please choose a floor plan file first." : "Сначала выберите файл с планом.");
  });
}

/** Загрузка с экрана /try: файл, при `area` — вписать в строку площади, «Построить 3D». Возвращает id задания. */
async function uploadArea(page: Page, lang: "en" | "ru", area: string | null): Promise<string> {
  await page.setExtraHTTPHeaders({ "x-forwarded-for": ip() });
  await page.goto(lang === "en" ? `${TRIAL_BASE}/try` : `${TRIAL_BASE}/try?lang=ru`);
  await page.locator('input[type="file"]').setInputFiles({ name: "plan-D.png", mimeType: "image/png", buffer: PNG });
  await expect(page.getByText("plan-D.png")).toBeVisible();
  if (area !== null) await page.getByTestId("try-area").fill(area);
  await page.locator("form").getByRole("button", { name: UP[lang].button }).click();
  await page.waitForURL(new RegExp(`/try/[A-Za-z0-9_-]{22}\\?k=[A-Za-z0-9_-]{22}&lang=${lang}$`), { timeout: 15_000 });
  return new URL(page.url()).pathname.split("/").pop()!;
}

// Поле «Общая площадь квартиры» (владелец TG 5917): необязательное; число уходит в текст объявления (`listing_text`) строкой, которую разбирает listing.py
test("площадь указана: число уходит в текст объявления, RU «Общая площадь: 54,3 м²», EN «Total area: 54.3 m²»", async ({ page }) => {
  for (const [lang, ввод, ждём] of [["ru", "54,3", "Общая площадь: 54,3 м²"], ["en", "54.3 m²", "Total area: 54.3 m²"]] as const) {
    const id = await uploadArea(page, lang, ввод);
    const [row] = await pg`select status, listing_text from trial_jobs where id = ${id}`;
    expect(row).toMatchObject({ status: "queued", listing_text: ждём });
  }
  // созданные задания никто не ведёт — убираем из очереди (иначе очередь пробы «занята» и воркер следующего теста возьмёт чужое)
  await pg`update trial_jobs set status = 'cancelled', finished_at = now(), lease_until = null where status in ('queued', 'running')`;
});

test("площадь не указана: план всё равно принят и ставится в очередь, текст объявления пуст", async ({ page }) => {
  for (const lang of ["ru", "en"] as const) {
    const id = await uploadArea(page, lang, null);
    const [row] = await pg`select status, listing_text from trial_jobs where id = ${id}`;
    expect(row!.status).toBe("queued");
    expect((row!.listing_text ?? "").trim()).toBe("");
  }
  // созданные задания никто не ведёт — убираем из очереди (иначе очередь пробы «занята» и воркер следующего теста возьмёт чужое)
  await pg`update trial_jobs set status = 'cancelled', finished_at = now(), lease_until = null where status in ('queued', 'running')`;
});

test("площадь не числом: подсказка под полем, запроса нет, после правки загрузка идёт", async ({ page }) => {
  await page.setExtraHTTPHeaders({ "x-forwarded-for": ip() });
  await page.goto(`${TRIAL_BASE}/try?lang=ru`);
  await page.locator('input[type="file"]').setInputFiles({ name: "plan-D.png", mimeType: "image/png", buffer: PNG });
  await page.getByTestId("try-area").fill("много");
  let posts = 0;
  page.on("request", (r) => { if (r.method() === "POST" && r.url().endsWith("/api/trial")) posts += 1; });
  await page.locator("form").getByRole("button", { name: UP.ru.button }).click();
  await expect(page.locator("form").getByRole("alert")).toHaveText("Площадь — числом, например 45 (или оставьте пустым).");
  expect(posts).toBe(0);
  expect(new URL(page.url()).pathname).toBe("/try");
  await page.getByTestId("try-area").fill("45");
  await expect(page.locator("form").getByRole("alert")).toHaveCount(0);                      // начали править — подсказка ушла
  await page.locator("form").getByRole("button", { name: UP.ru.button }).click();
  await page.waitForURL(/\/try\/[A-Za-z0-9_-]{22}\?k=/, { timeout: 15_000 });
  // созданные задания никто не ведёт — убираем из очереди (иначе очередь пробы «занята» и воркер следующего теста возьмёт чужое)
  await pg`update trial_jobs set status = 'cancelled', finished_at = now(), lease_until = null where status in ('queued', 'running')`;
});

// Текст к плану НЕ обязателен (владелец TG 5804, 16.12; до этого — обязателен, TG 2725): ручка принимает план без текста и с пробелами
test("текст не обязателен: загрузка без площади и с пробелами — 201, задание создано (правило — lib/trial/listing-rule.ts)", async ({ request }) => {
  for (const listing of [undefined, "  "]) {
    const r = await request.post(`${TRIAL_BASE}/api/trial`, {
      headers: { "x-forwarded-for": ip() },
      multipart: { consent: "yes", ...(listing === undefined ? {} : { listing }), file: { name: "plan-D.png", mimeType: "image/png", buffer: PNG } },
    });
    expect(r.status(), await r.text()).toBe(201);
    expect(((await r.json()) as { url?: string }).url).toMatch(/^\/try\/[A-Za-z0-9_-]{22}/);
  }
  // созданные задания никто не ведёт — убираем из очереди, иначе воркер следующего теста возьмёт чужое
  await pg`update trial_jobs set status = 'cancelled', finished_at = now(), lease_until = null where status in ('queued', 'running')`;
});

test("ключ ссылки неизвестен → «We can't find this tour»", async ({ page }) => {
  await page.goto(`${TRIAL_BASE}/try/${"Z".repeat(22)}`);
  await expect(page.getByRole("heading", { name: "We can't find this tour" })).toBeVisible();
  await expect(page.locator('meta[name="robots"]')).toHaveAttribute("content", /noindex/);
});

// Язык браузера — через locale контекста: заголовок accept-language поверх setExtraHTTPHeaders Chromium перебивает своим.
test.describe("русский браузер", () => {
test.use({ locale: "ru-RU" });
test("язык: браузер → переключатель → сохранённый выбор главнее браузера", async ({ page }) => {
  await page.goto(`${TRIAL_BASE}/try`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(UP.ru.h1); // язык браузера
  await page.locator("form").getByRole("button", { name: UP.ru.button }).click();
  await expect(page.locator("form").getByRole("alert")).toHaveText("Сначала выберите файл с планом.");
  const sw = page.getByTestId("trial-lang");
  await expect(sw).toHaveText(/^Русский\s*·\s*English$/);
  await sw.getByRole("link", { name: "English" }).click();
  await page.waitForURL(/\/try\?lang=en$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(UP.en.h1);
  await expect(page.getByRole("banner").getByTestId("trial-lang")).toBeVisible();                       // язык — в шапке справа
  // снова без языка в адресе: браузер русский, но человек выбрал English — открывается English
  await page.goto(`${TRIAL_BASE}/try`);
  await page.waitForURL(/\/try\?lang=en$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(UP.en.h1);
  await page.goto(`${TRIAL_BASE}/try/${"Z".repeat(22)}`);
  await page.waitForURL(new RegExp(`/try/Z{22}\\?lang=en$`));
  await expect(page.getByRole("heading", { name: "We can't find this tour" })).toBeVisible();
  await page.goto(`${TRIAL_BASE}/try/${"Z".repeat(22)}?lang=ru`); // адрес главнее сохранённого
  await expect(page.getByRole("heading", { name: "Тур не найден" })).toBeVisible();
});

test("тур: язык по телефону, переключатель внизу списка, ручной выбор главнее (TG 3329, 3339)", async ({ page, request }) => {
  const id = await upload(page, BEZ_RAZMEROV, "ru");
  const k = new URL(page.url()).searchParams.get("k")!;
  const lease = await claim(request, id);
  await publish(request, lease, "awaiting_check");
  await finish(request, lease, JSON.parse(await fs.readFile(FIXTURE, "utf8")));
  await expect(page.getByTestId("trial-done").getByRole("link", { name: "Посмотреть планировку" })).toBeVisible({ timeout: 10_000 });
  const tour = `${TRIAL_BASE}/try/${id}/tour/?k=${k}`;
  const knopka = (name: string) => page.locator("#langniz").getByRole("button", { name });
  await page.goto(tour);
  await expect(knopka("RU")).toHaveAttribute("aria-pressed", "true"); // браузер русский, языка в адресе нет
  await expect(page.getByRole("button", { name: "План до" })).toHaveCount(0); // лист «до» — во вкладке «Планировка»
  await expect(page.locator("#prav")).toHaveText("Правка плана"); // агенту, по его ключу
  await expect(page.getByRole("button", { name: "Поделиться" })).toHaveCount(0); // TG 3381
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.locator("#ssyl").click(); // агенту — ссылка покупателю, без ключа правки
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(`${TRIAL_BASE}/try/${id}/tour?quiz=1`);
  // «Планировка»: у покупателя на чертеже ничего не нажимается (TG 3410), у агента с ключом правка остаётся
  const ver = ((await (await page.request.get(`${TRIAL_BASE}/try/${id}/tour/version.json`)).json()) as { bundle: number }).bundle;
  const podtverdil = await request.post(`${TRIAL_BASE}/api/trial/${id}/confirm`,
    { data: { k, request_id: `e2e-plan-${id.slice(0, 8)}`, base_version: ver, rooms_ok: [] } });
  expect(podtverdil.status()).toBe(202); // покупателю тур открыт только после подтверждения агентом
  const pokupatel = await (await page.context().browser()!.newContext()).newPage();
  const podpis = (p: typeof page) => p.frameLocator("#d3").locator("#flatRooms svg text");
  const pravimye = (p: typeof page) => p.frameLocator("#d3").locator("#flatRooms [data-area][role=button]");
  await pokupatel.goto(`${TRIAL_BASE}/try/${id}/tour?quiz=1&vid=plan`);
  await expect(podpis(pokupatel)).toHaveText("12 м²");
  await expect(pravimye(pokupatel)).toHaveCount(0);
  // то же в прежнем туре (самооткат или `&staryj=1`): там рамки нет, чертёж прямо на странице
  await pokupatel.goto(`${TRIAL_BASE}/try/${id}/tour?quiz=1&staryj=1`);
  await expect(pokupatel.locator("#flatRooms svg text")).toHaveText("12 м²");
  await expect(pokupatel.locator("#flatRooms [data-area][role=button]")).toHaveCount(0);
  await page.goto(`${tour}&staryj=1`);
  await expect(page.locator("#flatRooms svg text")).toHaveText("12 м² ✎");
  await page.goto(`${tour}&vid=plan`);
  await expect(podpis(page)).toHaveText("12 м² ✎");
  await expect(pravimye(page)).toHaveCount(1);
  await pokupatel.context().close();
  // один адрес — две страницы по `Sec-Fetch-Dest`: кэш должен это знать
  expect((await request.get(`${TRIAL_BASE}/try/${id}/tour?quiz=1`)).headers()["vary"]).toContain("Sec-Fetch-Dest");
  await knopka("EN").click();
  await expect(knopka("EN")).toHaveAttribute("aria-pressed", "true");
  await expect(page).toHaveURL(/[?&]lang=en/);
  await expect(page.frameLocator("#d3").locator("body[data-e2e-tour]")).toBeAttached();
  await page.goto(tour);
  await expect(knopka("EN")).toHaveAttribute("aria-pressed", "true"); // выбор запомнен
  await page.goto(`${tour}&lang=ru`);
  await expect(knopka("RU")).toHaveAttribute("aria-pressed", "true"); // адрес главнее выбора
});
});
