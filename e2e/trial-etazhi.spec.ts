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
  await pg`update trial_rebuilds set status = 'failed', error_code = 'internal', finished_at = now() where status in ('queued', 'running')`;   // С4: claim пересборки — своей
});
test.afterAll(async () => { await pg?.end(); });

const ip = () => `10.9.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}`;
type Lease = { id: string; attempt: number; leaseToken: string };
/** Текст к плану обязателен (TG 2725): без чисел — ветки «размеров нет» те же, что раньше без текста. */
const BEZ_RAZMEROV = "без размеров";

/** Загрузка со ссылки владельца `/try?o=…`: ключ едет на страницу задания (UploadForm). */
async function upload(page: Page, withOwner = true): Promise<{ id: string; k: string }> {
  await page.setExtraHTTPHeaders({ "x-forwarded-for": ip() });
  await page.goto(`${BASE}/try?lang=ru${withOwner ? `&o=${OWN}` : ""}`);
  await page.locator('input[type="file"]').setInputFiles({ name: "plan-E.jpg", mimeType: "image/jpeg", buffer: await fs.readFile(SHEET) });
  await page.getByTestId("try-listing").evaluate((el, v) => { (el as HTMLInputElement).value = v; }, BEZ_RAZMEROV);
  await page.locator("form").getByRole("button", { name: "Построить 3D" }).click();
  await page.waitForURL(new RegExp(`/try/[A-Za-z0-9_-]{22}\\?k=[A-Za-z0-9_-]{22}&lang=ru${withOwner ? `&o=${OWN}` : ""}$`), { timeout: 15_000 });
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
  await expect(page.getByText("Фото плана получено")).toBeVisible();
  await expect(page.getByText("План читается")).toBeVisible();
  await expect(page.getByText("3D-план строится")).toBeVisible();
  await expect(page.getByText("3D-план сверяется с фото")).toBeVisible();
  await expect(page.getByText(/ваша очередь|Таблица размеров/)).toHaveCount(0);
  const lease = await claim(request, id);
  await stage(request, lease, "labels");
  await expect(steps.locator("li[data-state]", { hasText: "План читается" })).toHaveAttribute("data-state", "run", { timeout: 15_000 });
  await stage(request, lease, "walls");
  await expect(steps.locator("li[data-state]", { hasText: "3D-план сверяется с фото" })).toHaveAttribute("data-state", "run", { timeout: 15_000 });
  await snap(page, "hod-proveryaetsya");
  // T-20261130-proverka-gpt: проверяльщик формы плана (GPT) — стадия repair: тот же шаг «сверяется», у него пометка «Проверяем план…» (RU/EN)
  await stage(request, lease, "repair");
  await expect(steps.locator("li[data-state]", { hasText: "3D-план сверяется с фото" })).toContainText("Проверяем план…", { timeout: 15_000 });
  await expect(steps.locator("li[data-state]", { hasText: "3D-план сверяется с фото" })).toHaveAttribute("data-state", "run");
  await snap(page, "hod-proveryaem-plan");
  const urlRu = page.url();
  await page.goto(urlRu.replace("lang=ru", "lang=en"));
  await expect(steps.locator("li[data-state]", { hasText: "Checking the 3D plan against the photo" })).toContainText("Checking the plan…", { timeout: 15_000 });
  await snap(page, "hod-proveryaem-plan-en");
  await page.goto(urlRu);
  await expect(steps.locator("li[data-state]", { hasText: "3D-план сверяется с фото" })).toContainText("Проверяем план…", { timeout: 15_000 });
  await finish(request, lease, block("ready", { lista: { razmerDo: [1184, 1417], razmerPosle: [2152, 2576], k: 1.818, pochemu: "prokhody", maska: "ok", p10Do: 6, p10Posle: 11, kontrast: true }, ispravleno: [{ chto: "dver_balkona", storona: "right", komnata: "Лоджия" }], celostnost: [{ kod: "dver_v_pustotu", n: 2, komnaty: ["Коридор", "Кухня"] }, { kod: "kontur_ne_zamknut", n: 1, steny: ["w_top"] }] }), { status: "area", areaM2: 54.3, areaSrc: "both" });
  await page.waitForURL(new RegExp(`/try/${id}/check\\?o=${OWN}&k=${k}$`), { timeout: 20_000 });
  // страница итога Э4 (С1): строка итога бытовыми словами, лист крупно; плана ещё нет — кнопки 3D нет
  await expect(page.getByTestId("check-verdict")).toContainText("Прочитано, проверка прошла");
  await expect(page.getByTestId("check-reader")).toContainText("снимок 20261128-0400 от 28.11.2026 04:00 · контрольная сумма cc572784…");
  await expect(page.getByTestId("check-effort")).toHaveCount(0);   // агент не решал уровень (поля effort в итоге нет) — служебной строки нет; со строкой — отдельный тест ниже
  // T-20261130-risuyushchij-v5 (TG 2680): служебная строка «лист для модели» — размер до → после, узкий проход до → после, во сколько и почему, контраст; RU и EN, телефон и ПК — в кадрах
  await expect(page.getByTestId("check-lista")).toHaveText("Лист для модели: 1184×1417 → 2152×2576, ×1,82 (узкие проходы между стенами); узкий проход (p10) 6 → 11 т.; контраст поднят");
  await snap(page, "lista-dlya-modeli-ru");
  await page.goto(`${BASE}/try/${id}/check?o=${OWN}&k=${k}&lang=en`);
  await expect(page.getByTestId("check-lista")).toHaveText("Sheet for the model: 1184×1417 → 2152×2576, ×1.82 (narrow passages between walls); narrowest passages (p10) 6 → 11 px; contrast raised");
  await snap(page, "lista-dlya-modeli-en");
  // T-20261130-dver-balkona (TG 2730/2732): служебная строка «Исправлено кодом» — дверь балкона добавлена справа от окна; RU и EN, телефон и ПК — в кадрах
  await expect(page.getByTestId("check-ispravleno")).toHaveText("Fixed by code: loggia door added to the right of the window (there was none)");
  await snap(page, "ispravleno-dver-balkona-en");
  await page.goto(`${BASE}/try/${id}/check?o=${OWN}&k=${k}`);
  await expect(page.getByTestId("check-ispravleno")).toHaveText("Исправлено кодом: дверь на лоджию добавлена справа от окна (не было ни одной)");
  await snap(page, "ispravleno-dver-balkona-ru");
  // T-20261130-celostnost-plana (TG 2857, совет 132): служебная строка «Целостность плана» — по строке на вид огреха, RU и EN; не звонок, на вердикт не влияет
  await expect(page.getByTestId("check-celostnost")).toHaveText([
    "Целостность плана: двери в пустоту: 2 (рядом «Коридор», «Кухня»)",
    "Целостность плана: наружные стены не замыкают контур (внутренние стены на внешнем краю: w_top)",
  ]);
  await expect(page.getByTestId("check-verdict")).toContainText("Прочитано, проверка прошла");
  await snap(page, "celostnost-plana-ru");
  await page.goto(`${BASE}/try/${id}/check?o=${OWN}&k=${k}&lang=en`);
  await expect(page.getByTestId("check-celostnost")).toHaveText([
    "Plan integrity: doors into nothing: 2 (next to “Коридор”, “Кухня”)",
    "Plan integrity: outer walls do not close the outline (interior walls on the outer edge: w_top)",
  ]);
  await snap(page, "celostnost-plana-en");
  await page.goto(`${BASE}/try/${id}/check?o=${OWN}&k=${k}`);
  await expect(page.getByTestId("check-lista")).toBeVisible();
  await expect(page.getByTestId("check-scale")).toContainText("Масштаб подтверждён по общей площади 54,3 м²");
  await expect(page.getByTestId("check-soon")).toHaveCount(0);   // «пока нет: правка стен» снято (T-20261130-2d-otkat): тяга стены сохраняется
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
  await page.getByLabel("Общий комментарий").fill("На кухне два окна, а прочитано одно");
  await page.getByTestId("learn-send").click();
  await page.waitForURL(new RegExp(`/try\\?lang=ru&o=${OWN}$`), { timeout: 15_000 });
  await expect(page.locator('input[type="file"]')).toHaveCount(1);
  expect(await mark(id)).toMatchObject([{ mark: "learn", comment: "На кухне два окна, а прочитано одно", reader: "etazhi", snapshot: "20261128-0400",
    verdict: "ready", sheet_sha: "0123456789abcdef", synced_at: null }]);
});

// «Служебный режим» (владелец 30.11, TG 2363, `lib/trial/sluzhebny.ts`): на итоговой странице без ключа владельца — кнопка; нажатие → ручка → страница проверки
// с серверным ключом (в адресе страницы итога и в её коде ключа нет). Пока кнопка включена, автоперехода в тур через 2,5 с нет (директор router 30.11).
// T-20261130-effort-po-kachestvu (TG 2647/2648): служебная строка «качество листа → размышление агента» — отдельный тест (свой лист, свой claim/finish): не раздувает «ход» и С4 по сроку 30 с
test("служебная строка «качество листа → размышление»: по-русски и по-английски; без поля effort строки нет", async ({ page, request }) => {
  const { id, k } = await upload(page);
  const lease = await claim(request, id);
  await stage(request, lease, "walls");
  await finish(request, lease, block("ready", { effort: { kachestvo: "плохой", prichina: "фото", effort: "xhigh", istochnik: "pravilo" } }), { status: "area", areaM2: 54.3, areaSrc: "both" });
  await page.waitForURL(new RegExp(`/try/${id}/check\\?o=${OWN}&k=${k}$`), { timeout: 20_000 });
  await expect(page.getByTestId("check-effort")).toHaveText("Качество листа: плохой (фото) → размышление: xhigh (предмаксимальный)");
  await snap(page, "effort-kachestvo-ru");
  await page.goto(`${BASE}/try/${id}/check?o=${OWN}&k=${k}&lang=en`);
  await expect(page.getByTestId("check-effort")).toHaveText("Sheet quality: bad (a photo) → reasoning: xhigh (near-max)");
  await snap(page, "effort-kachestvo-en");
});

test("служебный режим: на итоге без ключа — кнопка; нажатие открывает страницу проверки; у владельца со ссылкой кнопки нет", async ({ page, request }) => {
  const { id, k } = await upload(page, false);
  expect(page.url()).not.toContain(OWN);
  const lease = await claim(request, id);
  await stage(request, lease, "labels");
  await finish(request, lease, block("ready"), { status: "area", areaM2: 54.3, areaSrc: "both" });
  const btn = page.getByTestId("trial-staff");
  await expect(btn).toBeVisible({ timeout: 20_000 });
  await expect(btn).toHaveText("Служебный режим");
  expect(await page.content()).not.toContain(OWN);                   // ключа в коде страницы нет
  await expect(page.getByRole("heading", { name: "Не получилось собрать тур" })).toBeVisible();   // стенд кладёт итог без тура — страница «тура не вышло»: кнопка и тут (страница итога с туром — та же ссылка из `TrialResult`)
  await page.waitForTimeout(3_500);                                   // дольше 2,5 с: сам в тур не ушёл, кнопка на месте
  await expect(btn).toBeVisible();
  expect(new URL(page.url()).pathname).toBe(`/try/${id}`);
  await snap(page, "b-sluzhebny-knopka");
  const box = (await btn.boundingBox())!;
  expect(box.height).toBeGreaterThanOrEqual(44);                     // палец
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await btn.click();
  await page.waitForURL(new RegExp(`/try/${id}/check\\?o=${OWN}&k=${k}$`), { timeout: 20_000 });
  await expect(page.getByTestId("check-verdict")).toContainText("Прочитано, проверка прошла");
  // −контроль: ручка без ключа правки тоже ведёт на проверку; у задания, которого нет, — 404
  const r = await request.get(`${BASE}/api/trial/${id}/sluzhebny`, { maxRedirects: 0 });
  expect(r.status()).toBe(302);
  expect(r.headers()["location"]).toBe(`/try/${id}/check?o=${OWN}`);
  expect((await request.get(`${BASE}/api/trial/${"B".repeat(22)}/sluzhebny`, { maxRedirects: 0 })).status()).toBe(404);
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
  await page.getByLabel("Общий комментарий").fill("Кладовая слита с коридором");
  await snap(page, "b-na-pravku");
  await page.getByTestId("learn-send").click();
  await page.waitForURL(new RegExp(`/try\\?lang=ru&o=${OWN}$`), { timeout: 15_000 });
  expect((await mark(id)).map((m) => [m.mark, m.comment])).toEqual([["learn", "Кладовая слита с коридором"]]);
  await putPlan(request, id);                                       // план не прошёл проверку — 3D всё равно есть, с пометкой (TG 2037)
  await page.goto(`${BASE}/try/${id}/check?o=${OWN}&k=${k}`);       // вернулся — видно, что ушло
  await expect(page.getByTestId("mark-saved")).toContainText("Сохранено: общий комментарий — «Кладовая слита с коридором»");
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

test("Э4: строка улучшателя — «исходник + улучшенное», «Посмотреть задание», улучшенный лист на весь экран; «только исходник» — с причиной; без улучшателя строки нет", async ({ page, request }) => {
  const { id, k } = await upload(page);
  const lease = await claim(request, id);
  const webp = (await fs.readFile(path.join(process.cwd(), "tests/fixtures/trial-uluchsh/uluchsh.webp"))).toString("base64");
  const up = await request.post(`${BASE}/api/trial/worker/${id}/uluchsh`, { headers: AUTH, data: { id, state: "ok", webp } });
  expect(up.status(), await up.text()).toBe(200);
  const U = { chitali: "ishodnik+uluchshennoe", versiya: "A9d", md5: "6936f23d", W: 398, H: 418, snapshotP: "20261129-1832-uluchsh-P", ploshchad: "Общая площадь квартиры: 41,5 м²",
    stroka: "Вторая картинка — чистая схема, нарисованная с этого листа; её подписи могут быть неполными." };
  await finish(request, lease, block("ready", { uluchshenie: U, zadaniya: [ZAD_UL] }), { status: "area", areaM2: 41.5, areaSrc: "both" });
  await page.waitForURL(new RegExp(`/try/${id}/check\\?o=${OWN}&k=${k}$`), { timeout: 20_000 });
  await expect(page.getByTestId("check-uluchsh-line")).toHaveText("читали: исходник + улучшенное");
  await expect(page.getByTestId("step-uluchshatel-task-text")).toHaveCount(0);
  await snap(page, "e-uluchsh-chitali");
  await page.getByTestId("step-uluchshatel-task").click();
  const text = page.getByTestId("step-uluchshatel-task-text");
  await expect(text).toContainText("версия A9d-6936f23d (md5 cccc3333)");                   // задание, как ушло агенту (из трассы), не копия на сайте
  await expect(text).toContainText('viewBox="0 0 398 418"');
  await expect(text).toContainText("Общая площадь квартиры: 41,5 м²");
  await expect(text).toContainText("ТЕКСТ-УЛУЧШАТЕЛЯ");
  await snap(page, "e-uluchsh-zadanie");
  await page.getByTestId("step-uluchshatel-task").click();
  await expect(text).toHaveCount(0);
  await page.getByTestId("check-uluchsh-look").click();
  const zoomImg = page.locator("img[src*='/uluchsh/image']");
  await expect(zoomImg).toBeVisible();
  await expect.poll(() => zoomImg.evaluate((e: HTMLImageElement) => e.naturalWidth)).toBeGreaterThan(100);
  full = true; await snap(page, "e-uluchsh-krupno"); full = false;
  await page.keyboard.press("Escape");
  await expect(zoomImg).toHaveCount(0);
  await pg`update trial_jobs set status = 'cancelled', finished_at = now() where id = ${id}`;

  const b = await upload(page);                                     // только исходник: причина словами, «Посмотреть улучшенное» нет
  const lb = await claim(request, b.id);
  await finish(request, lb, block("ready", { uluchshenie: { chitali: "ishodnik", why: "chertezh", versiya: "A9d", md5: "6936f23d" } }), { status: "area", areaM2: 41.5, areaSrc: "both" });
  await page.waitForURL(new RegExp(`/try/${b.id}/check\\?o=`), { timeout: 20_000 });
  await expect(page.getByTestId("check-uluchsh-line")).toHaveText("читали: только исходник — улучшенная схема не прошла проверку чертежа");
  await expect(page.getByTestId("check-uluchsh-look")).toHaveCount(0);
  await page.waitForTimeout(1500);
  await expect(page.getByTestId("step-uluchshatel")).toHaveCount(0);             // −контроль: задания улучшателя в результате нет (агент не звался) — кнопок шага нет
  await snap(page, "e-uluchsh-tolko-ishodnik");

  const c = await upload(page);                                     // улучшателя не было: строки нет
  const lc = await claim(request, c.id);
  await finish(request, lc, block("ready"), { status: "area", areaM2: 41.5, areaSrc: "both" });
  await page.waitForURL(new RegExp(`/try/${c.id}/check\\?o=`), { timeout: 20_000 });
  await expect(page.getByTestId("check-uluchsh")).toHaveCount(0);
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

// С4 (T-try-S4): окна и двери владельца. Данные — переходник Этажей с рамкой листа и план для 3D с площадями внутри стен (fill_areas воркера);
// фикстура — trial-ask-sheet.jpg (рамка 64,64 и 1 px/см); настоящий лист — TRY_S4_REAL=<папка с sheet.jpg, result.json, plan-areas.json>
// (готовит ~/remlab-logs/try-s4-e2e/prep.py). Сборка — панели результата, как у воркера (`trial.panels`, src_id = id комнаты результата).
const S4 = process.env.TRY_S4_REAL;
const S4_SHEET = S4 ? path.join(S4, "sheet.jpg") : path.join(process.cwd(), "tests/fixtures/trial-ask-sheet.jpg");
const S4_RESULT = S4 ? path.join(S4, "result.json") : path.join(process.cwd(), "tests/fixtures/trial-s4-result.json");
const S4_PLAN = S4 ? path.join(S4, "plan-areas.json") : path.join(process.cwd(), "tests/fixtures/trial-s4-plan.json");
type S4Room = { id: string; name: string; kind: string; contour: number[][]; bbox: unknown; areaM2?: number };
const S4_GEO = { w: 400, d: 300, title: "Гостиная", openings: [], radiators: [] };
type S4Panel = { id: string; title?: string; sheet?: unknown; rooms: S4Room[]; openings: unknown[] };

const sha256 = async (s: string) => (await import("node:crypto")).createHash("sha256").update(s).digest("hex");
async function s4Bundle(api: APIRequestContext, lease: Lease, panels: S4Panel[]) {
  const bundle = s4BundleText(lease.id, panels);
  const r = await api.post(`${BASE}/api/trial/worker/bundle`, { headers: AUTH, data: { ...lease, bundle, sha256: await sha256(bundle) } });
  expect(r.status(), await r.text()).toBe(200);
}
function s4BundleText(jobId: string, panels: S4Panel[]): string {
  return JSON.stringify({
    trial: { job_id: jobId, scale: "area", panels: panels.map((p) => ({ id: p.id, title: p.title ?? null, sheet: p.sheet ?? null, walls: [], openings: p.openings,
      rooms: p.rooms.map((r, j) => ({ id: `room-${j}`, src_id: r.id, name: r.name, kind: r.kind, contour: r.contour, bbox: r.bbox, areaM2: r.areaM2 ?? null })) })) },
    room: S4_GEO, rooms_geo: { living: S4_GEO },
    apartment_rooms: [{ id: "living", furniture_state: "awaiting_check", furniture_text: "Размер может быть неточным." }],
    variants: [{ id: "trial-living", room_id: "living", style: "scandi", items: [], pending: false, furniture_state: "awaiting_check" }],
    feeds: {}, rules: {}, quiz: { questions: [{ id: "style" }] },
  });
}

test("С4: окна и двери — лист и план в одном масштабе, выбор, сдвиг, ширина, добавить, удалить; «Сохранить» → пересборка → готово; во весь экран", async ({ page, request }) => {
  test.slow(); // С4 снимает много кадров, на базе 27–29 с при нагрузке — 30.11 директор
  await page.setExtraHTTPHeaders({ "x-forwarded-for": ip() });
  await page.goto(`${BASE}/try?lang=ru&o=${OWN}`);
  await page.locator('input[type="file"]').setInputFiles({ name: "plan-S4.jpg", mimeType: "image/jpeg", buffer: await fs.readFile(S4_SHEET) });
  await page.getByTestId("try-listing").evaluate((el, v) => { (el as HTMLInputElement).value = v; }, BEZ_RAZMEROV);
  await page.locator("form").getByRole("button", { name: "Построить 3D" }).click();
  await page.waitForURL(new RegExp(`/try/[A-Za-z0-9_-]{22}\\?k=`), { timeout: 15_000 });
  const u = new URL(page.url());
  const id = u.pathname.split("/").pop()!;
  const lease = await claim(request, id);
  const res = JSON.parse(await fs.readFile(S4_RESULT, "utf8")) as { panels: S4Panel[] } & Record<string, unknown>;
  await s4Bundle(request, lease, res.panels);
  const plan = JSON.parse(await fs.readFile(S4_PLAN, "utf8")) as { levels: { rooms: { area: number }[] }[] };
  const total = Math.round(plan.levels[0]!.rooms.reduce((a, r) => a + r.area, 0) * 10) / 10;     // масштаб подтверждён по общей площади
  const fin = await request.post(`${BASE}/api/trial/worker/result`, { headers: AUTH,
    data: { ...lease, result: { ...res, scale: { ...(res.scale as object), status: "area", areaM2: total, areaSrc: "both" }, etazhi: block("ready") }, spentUsd: 0.1 } });
  expect(fin.status(), await fin.text()).toBe(200);
  expect((await request.post(`${BASE}/api/trial/worker/${id}/plan`, { headers: AUTH, data: { id, plan } })).status()).toBe(200);
  await page.waitForURL(new RegExp(`/try/${id}/check\\?o=`), { timeout: 20_000 });

  // обзор: слева «Исходная планировка» — лист в том же масштабе, справа «3D план»; площадь — из плана для 3D (внутри стен), одна с 3D
  await expect(page.getByText("Исходная планировка", { exact: true })).toBeVisible();
  await expect(page.getByText("3D план", { exact: true })).toBeVisible();
  await expect(page.getByTestId("check-sheet-same")).toBeVisible();
  await expect(page.getByTestId("check-sheet-approx")).toHaveCount(0);
  const p2d = page.getByTestId("plan-2d");
  await expect(p2d).toBeVisible();
  const area0 = plan.levels[0]!.rooms[0]!.area;
  expect(Number(await p2d.locator('[data-room="p0-r0"] [data-area]').getAttribute("data-area"))).toBeCloseTo(area0, 2);
  const nOps = res.panels[0]!.openings.length;
  await expect(p2d.locator("[data-op]")).toHaveCount(nOps);
  await snap(page, "s4-1-obzor");

  // выбор двери → полоса правки; сдвиг и ширина → «Правок: 1»
  await p2d.locator('[data-hit="s0"]').click();
  await expect(page.getByTestId("plan-editbar")).toBeVisible();
  const w0 = Number((await page.getByTestId("plan-width").innerText()).replace(/\D/g, ""));
  await page.getByTestId("plan-move-fwd").click();
  await page.getByTestId("plan-wide").click();
  await expect(page.getByTestId("plan-width")).toContainText(String(w0 + 10));
  await expect(page.getByTestId("plan-savebar")).toContainText("Правок: 1");
  await snap(page, "s4-2-vybor");
  // добавить окно на наружную стену (нажатием на стену); удалить третий проём (s2)
  await page.getByTestId("plan-add-window").click();
  await expect(page.getByTestId("plan-addbar")).toBeVisible();
  const wb = (await p2d.locator("[data-wall]").first().boundingBox())!;      // мишень стены — линия толщиной в штрих: высота рамки 0, жмём в точку стены
  await page.mouse.click(wb.x + wb.width * 0.3, wb.y + wb.height / 2);
  await expect(p2d.locator("[data-op]")).toHaveCount(nOps + 1);
  await p2d.locator('[data-hit="s2"]').click();
  await page.getByTestId("plan-delete").click();
  await expect(page.getByTestId("plan-savebar")).toContainText("Правок: 3");
  await snap(page, "s4-3-pravki");

  // «Сохранить» → пересборка (одна, сразу, без черновика); правки в базе
  await page.getByTestId("plan-save").click();
  await expect(page.getByTestId("plan-rebuild")).toBeVisible({ timeout: 10_000 });
  await expect.poll(async () => (await pg`select 1 from trial_rebuilds where job_id = ${id}`).length,
    { timeout: 10_000, message: await page.getByTestId("owner-check").innerText() }).toBe(1);
  await expect(page.getByTestId("plan-msg")).toHaveCount(0);
  await snap(page, "s4-4-peresborka");
  const rb = await pg`select id, kind, status from trial_rebuilds where job_id = ${id}`;
  expect(rb.map((r) => [r.kind, r.status])).toEqual([["edit", "queued"]]);
  const eds = await pg`select op_key, removed, draft from trial_opening_edits where job_id = ${id} order by op_key`;
  expect(eds).toHaveLength(3);
  expect(eds.every((e) => e.draft === null)).toBe(true);
  expect(eds.find((e) => e.op_key === "p0|s2")?.removed).toBe(true);

  // воркер Этажей (умеет только edit) берёт пересборку, берёт ИСХОДНЫЙ план, кладёт план с правками (исходный цел) и новую версию данных;
  // страница сама видит «готово» и рисует новую версию без «Правок: N».
  // TRY_S4_WORKER="<python> <драйвер>" (DEV) — НАСТОЯЩИЙ воркер: claim → etazhi_edit (все три правки на канон → trial_bundle → publish) →
  // plan_edits.from_result → план с правками. Без него (CI: нет venv сборщика) — подмена: правки, как сделал бы воркер, только снятие s2.
  const REAL = process.env.TRY_S4_WORKER;
  if (REAL) {
    test.setTimeout(480_000);
    const [py, drv] = REAL.split(" ");
    const { execFile } = await import("node:child_process");
    const out = await new Promise<string>((ok, no) => execFile(py!, [drv!, BASE, TRIAL_TOKEN, process.cwd(), "360"], { timeout: 400_000 },
      (e, so, se) => (e ? no(new Error(`${e.message}\n${so}\n${se.slice(-3000)}`)) : ok(so))));
    expect(out).toContain("rebuilt");
  } else {
    const cl = await request.post(`${BASE}/api/trial/worker/claim`, { headers: AUTH, data: { workerId: "e2e-etazhi", version: "e2e", rebuilds: true, edit: true } });
    const got = ((await cl.json()) as { rebuild: { id: string; attempt: number; leaseToken: string; kind: string; baseVersion: number } | null }).rebuild!;
    expect([got.id, got.kind]).toEqual([rb[0]!.id, "edit"]);
    expect((await (await request.get(`${BASE}/api/trial/worker/${id}/plan`, { headers: AUTH })).json()).plan).toEqual(plan);
    const lv0 = plan.levels[0] as unknown as { openings: unknown[] };
    const edited = { ...plan, levels: [{ ...lv0, openings: lv0.openings.filter((_, i) => i !== 2) }] };
    expect((await request.post(`${BASE}/api/trial/worker/${id}/plan`, { headers: AUTH, data: { id, plan: edited, edited: true } })).status()).toBe(200);
    const nb = s4BundleText(id, res.panels.map((p) => ({ ...p, openings: p.openings.filter((_, i) => i !== 2) })));
    const pub = await request.post(`${BASE}/api/trial/worker/rebuild/publish`, { headers: AUTH,
      data: { id: got.id, attempt: got.attempt, leaseToken: got.leaseToken, jobId: id, bundle: nb, sha256: await sha256(nb) } });
    expect(pub.status(), await pub.text()).toBe(200);
  }
  expect((await (await request.get(`${BASE}/api/trial/worker/${id}/plan`, { headers: AUTH })).json()).plan).toEqual(plan);   // исходный не тронут
  await expect(page.getByTestId("plan-msg")).toContainText("Готово: план и 3D пересобраны с вашими правками.", { timeout: 20_000 });
  await expect(page.getByTestId("plan-rebuild")).toHaveCount(0);
  await expect(page.getByTestId("plan-savebar")).toHaveCount(0);
  await expect(p2d.locator("[data-op]")).toHaveCount(REAL ? nOps : nOps - 1);          // настоящий: −окно s2 +новое окно; подмена: только −s2
  await snap(page, "s4-5-gotovo");

  // нажатие на любую картинку — окно на весь экран в полном качестве (лист — картинкой, план — рисунком)
  for (const v of VIEWS) {
    await page.setViewportSize({ width: v.width, height: v.height });
    for (const [btn, modal, name] of [["check-sheet-open", "sheet-zoom", "list"], ["plan-zoom-open", "plan-zoom", "plan"]] as const) {
      await page.getByTestId(btn).click();
      await expect(page.getByTestId(modal)).toBeVisible();
      const dir = process.env.TRY_SNIMKI;
      if (dir) { await page.waitForTimeout(250); await page.screenshot({ path: path.join(dir, `s4-6-${name}-ves-ekran-${v.tag}.png`) }); }
      await page.keyboard.press("Escape");
      await expect(page.getByTestId(modal)).toHaveCount(0);
    }
  }
  await page.setViewportSize({ width: 1440, height: 900 });

  // 3D — по плану с правками; площадь та же, без «~» (не оценка по контуру)
  const a2d = (await p2d.locator('[data-room="p0-r0"] [data-area]').textContent())!.replace(/\s*м²$/, "").replace(",", ".");
  const href = (await page.getByTestId("check-3d").getAttribute("href"))!;
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(`${BASE}${href}`);
  await expect(page.locator("canvas").first()).toBeVisible({ timeout: 20_000 });
  await page.waitForTimeout(1500);
  // подписи 3D — на холсте; та же цифра: план, который открыл просмотрщик, несёт площадь комнаты (без неё Planwalk пишет «~» по контуру),
  // и в формате Planwalk (Intl, ≤2 знаков — без округления, TG 4196) она равна подписи под 2D
  const src = new URL(href, BASE).searchParams.get("plan")!;
  const shown = (await (await request.get(new URL(src, BASE).toString())).json()) as { levels: { rooms: { area?: number }[] }[] };
  const a3d = shown.levels[0]!.rooms[0]!.area;
  expect(a3d).toBeGreaterThan(0);
  if (REAL) {   // 3D — план с тремя правками: s2 снят, новое окно есть, дверь шире на 10 см
    type Op = { id: string; type?: string; kind?: string; width?: number };
    const o0 = (plan.levels[0] as unknown as { openings: Op[] }).openings, o1 = (shown.levels[0] as unknown as { openings: Op[] }).openings;
    expect(o1).toHaveLength(o0.length);
    expect(o1.map((o) => o.id)).not.toContain(o0[2]!.id);
    expect(o1.filter((o) => !o0.some((p) => p.id === o.id))).toHaveLength(1);
    expect(o1.find((o) => o.id === o0[0]!.id)!.width).not.toBe(o0[0]!.width);
  }
  expect(new Intl.NumberFormat("en", { maximumFractionDigits: 2 }).format(a3d!)).toBe(a2d);
  full = true; await snap(page, "s4-7-3d"); full = false;
  expect(errors).toEqual([]);
});

const ZAD = (shag: "labels" | "reader") => ({
  shag, nazvanie: shag === "labels" ? "Таблица комнат (Gemini)" : "Чтение плана (Opus)", model: shag === "labels" ? "gemini-3.8-flash" : "claude-opus-5-5",
  versiya: shag === "labels" ? "labels7-try" : "P-9e6f2346", md5: shag === "labels" ? "aaaa1111" : "bbbb2222",
  text: shag === "labels" ? "Ты читаешь подписи комнат на плане. ТЕКСТ-GEMINI" : "Ты читаешь план этажа. ТЕКСТ-OPUS",
});
// задание улучшателя, как ушло агенту (`try_etazhi.zadanie_uluchsh` из трассы; совет 110 § 1): размер листа и площадь объявления уже вписаны улучшателем
const ZAD_UL = { shag: "uluchsh", nazvanie: "Улучшатель плохих фото (Opus)", model: "claude-opus-5-5", versiya: "A9d-6936f23d", md5: "cccc3333",
  text: 'Перерисуй план чистой схемой. <svg viewBox="0 0 398 418"> ТЕКСТ-УЛУЧШАТЕЛЯ\nОбщая площадь квартиры: 41,5 м²' };

test("служебные кнопки Э4: у Gemini, улучшателя и Opus — «Задание» и «Комментарий» → learn с шагом; тексты в публичный результат не уходят", async ({ page, request }) => {
  const { id, k } = await upload(page);
  const lease = await claim(request, id);
  const webp = (await fs.readFile(path.join(process.cwd(), "tests/fixtures/trial-uluchsh/uluchsh.webp"))).toString("base64");
  expect((await request.post(`${BASE}/api/trial/worker/${id}/uluchsh`, { headers: AUTH, data: { id, state: "ok", webp } })).status()).toBe(200);
  const U = { chitali: "ishodnik", why: "chertezh", versiya: "A9d", md5: "6936f23d" };
  await finish(request, lease, block("ready", { uluchshenie: U, zadaniya: [ZAD("labels"), ZAD_UL, ZAD("reader")] }), { status: "area", areaM2: 41.5, areaSrc: "both" });
  await page.waitForURL(new RegExp(`/try/${id}/check\\?o=${OWN}&k=${k}$`), { timeout: 20_000 });
  for (const shag of ["labels", "uluchshatel", "reader"]) await expect(page.getByTestId(`step-${shag}`)).toBeVisible({ timeout: 10_000 });
  await expect(page.getByTestId("step-labels-task-text")).toHaveCount(0);
  await page.getByTestId("step-labels-task").click();
  await expect(page.getByTestId("step-labels-task-text")).toContainText("версия labels7-try (md5 aaaa1111)");
  await expect(page.getByTestId("step-labels-task-text")).toContainText("ТЕКСТ-GEMINI");
  await page.getByTestId("step-reader-task").click();
  await expect(page.getByTestId("step-reader-task-text")).toContainText("ТЕКСТ-OPUS");
  await snap(page, "e-knopki-zadanie");
  await expect(page.getByTestId("step-reader-save")).toBeDisabled();             // пустой комментарий не уходит
  await page.getByTestId("step-reader-comment").fill("Читатель не увидел вход в кладовую");
  await page.getByTestId("step-reader-save").click();
  await expect(page.getByTestId("step-reader-msg")).toHaveText("Сохранено");
  await page.getByTestId("step-labels-comment").fill("Ванная подписана как санузел");
  await page.getByTestId("step-labels-save").click();
  await expect(page.getByTestId("step-labels-msg")).toHaveText("Сохранено");
  await page.getByTestId("step-uluchshatel-comment").fill("Перерисовка теряет двери");
  await page.getByTestId("step-uluchshatel-save").click();
  await expect(page.getByTestId("step-uluchshatel-msg")).toHaveText("Сохранено");
  await snap(page, "e-knopki-sohraneno");
  const ms = await pg`select mark, reader, rules, comment from trial_owner_marks where job_id = ${id} and mark = 'learn' order by id`;
  expect(ms.map((m) => ({ reader: m.reader, rules: m.rules, comment: m.comment }))).toEqual([
    { reader: "reader", rules: [{ code: "reader", text: "P-9e6f2346:bbbb2222" }], comment: "Читатель не увидел вход в кладовую" },
    { reader: "labels", rules: [{ code: "labels", text: "labels7-try:aaaa1111" }], comment: "Ванная подписана как санузел" },
    { reader: "uluchshatel", rules: [{ code: "uluchshatel", text: "ok" }], comment: "Перерисовка теряет двери" },
  ]);

  const res = await request.get(`${BASE}/api/trial/${id}/result?k=${k}`);       // публичный результат: ни текстов, ни ключа zadaniya
  const body = await res.text();
  expect(body).not.toContain("ТЕКСТ-OPUS");
  expect(body).not.toContain("ТЕКСТ-GEMINI");
  expect(body).not.toContain("ТЕКСТ-УЛУЧШАТЕЛЯ");
  expect(body).not.toContain("zadaniya");
  for (const q of ["", `?k=${k}`, "?o=" + "Z".repeat(40)]) expect((await request.get(`${BASE}/api/trial/${id}/zadaniya${q}`)).status(), q).toBe(404);
  expect((await request.post(`${BASE}/api/trial/${id}/zadaniya`, { data: { shag: "reader", comment: "x" } })).status()).toBe(404);
  const own = await request.get(`${BASE}/api/trial/${id}/zadaniya?o=${OWN}`);
  expect(((await own.json()) as { zadaniya: { shag: string }[] }).zadaniya.map((z) => z.shag)).toEqual(["labels", "uluchsh", "reader"]);
});

// Пометки правок человека у комнат (совет 107 § 1, ответ 99 ❓2): результаты мерки plan-ruki (router-1, pr-mera/out) с `rooms[].ruki`/`rooms[].sverka`,
// как их кладёт сборка (`try_etazhi.py`); сборщик фикстур — ~/remlab-logs/router-2-chk/ruki_fixtures.py. oGP7 — правка уложена (серая) + сверка С5
// (жёлтые), 27BsTF — не уложилась (жёлтая «— поправьте»), фикстура A без правок — пометок нет. «Поправить» нет: Э2 после «Далее» закрыта, редактор не влит.
const RUKI = path.join(process.cwd(), "tests/fixtures/trial-ruki");
for (const c of [
  { name: "oGP7", file: "oGP7-result.json", grey: ["Комната 1 — по вашим цифрам (на плане было 4,05 м)"],
    yellow: ["Комната 2 — размер не сходится с листом: 1,79 м против 1,23 м; площадь не сходится с листом: 6,7 м² против 4,5 м²"], count: 5,
    en: ["Комната 1 — per your figures (the plan had 4.05 m)", "Санузел — size does not match the sheet: 1.78 m vs 1.23 m; area does not match the sheet: 3.6 m² vs 2.4 m²"] },
  { name: "27BsTF", file: "27BsTF-result.json", grey: [],
    yellow: ["Комната 1 — ваш размер 5,18 м не получилось уложить: стена наружная, её не двигаем — поправьте"], count: 1,
    en: ["Комната 1 — your size 5.18 m could not be fitted: it is an outer wall, we do not move it — please correct"] },
  { name: "bez-pravok", file: null, grey: [], yellow: [], count: 0, en: [] },
]) {
  test(`Э4: пометки правок человека у комнат — ${c.name}`, async ({ page, request }) => {
    const { id, k } = await upload(page);
    const lease = await claim(request, id);
    if (c.file) {
      const res = JSON.parse(await fs.readFile(path.join(RUKI, c.file), "utf8")) as Record<string, unknown>;
      const r = await request.post(`${BASE}/api/trial/worker/result`, { headers: AUTH, data: { ...lease, result: { ...res, etazhi: block("ready") }, spentUsd: 0.1 } });
      expect(r.status(), await r.text()).toBe(200);
    } else {
      await finish(request, lease, block("ready"), { status: "area", areaM2: 54.3, areaSrc: "both" });
    }
    await page.goto(`${BASE}/try/${id}/check?o=${OWN}&k=${k}`);
    await expect(page.getByTestId("check-verdict")).toBeVisible();
    const notes = page.getByTestId("check-room-note");
    await expect(notes).toHaveCount(c.count);
    for (const t of c.grey) await expect(notes.filter({ hasText: t })).toHaveAttribute("data-tone", "grey");
    for (const t of c.yellow) await expect(notes.filter({ hasText: t })).toHaveAttribute("data-tone", "yellow");
    if (!c.count) await expect(page.getByTestId("check-room-notes")).toHaveCount(0);
    await expect(page.getByTestId("check-plan-card").getByRole("link", { name: "Поправить" })).toHaveCount(0);
    // строки помещаются на телефоне: ни одна пометка не шире карточки
    await page.setViewportSize({ width: 375, height: 667 });
    const card = (await page.getByTestId("check-plan-card").boundingBox())!;
    for (const b of await notes.evaluateAll((els) => els.map((e) => e.getBoundingClientRect().right))) expect(b).toBeLessThanOrEqual(card.x + card.width + 0.5);
    await page.setViewportSize({ width: 1440, height: 900 });
    const dir = process.env.TRY_SNIMKI;
    if (dir && c.count) {
      await fs.mkdir(dir, { recursive: true });
      for (const v of VIEWS) {
        await page.setViewportSize({ width: v.width, height: v.height });
        await page.getByTestId("check-room-notes").scrollIntoViewIfNeeded();
        await page.waitForTimeout(250);
        await page.screenshot({ path: path.join(dir, `pometki-${c.name}-${v.tag}.png`) });
      }
      await page.setViewportSize({ width: 1440, height: 900 });
    }
    // EN: переключатель внизу держит ключи владельца (до 29.11 вёл на 404), пометки — tekst_en (plan-ruki.json:teksty_en)
    await page.getByTestId("trial-lang").getByRole("link", { name: "English" }).click();
    await page.waitForURL(new RegExp(`/try/${id}/check\\?o=${OWN}&k=${k}&lang=en$`), { timeout: 15_000 });
    await expect(page.getByTestId("check-verdict")).toBeVisible();
    await expect(notes).toHaveCount(c.count);
    for (const t of c.en) await expect(notes.filter({ hasText: t })).toHaveCount(1);
    if (c.count) await expect(notes.filter({ hasText: "не сходится" })).toHaveCount(0);
    if (dir && c.count) {
      for (const v of VIEWS) {
        await page.setViewportSize({ width: v.width, height: v.height });
        await page.getByTestId("check-room-notes").scrollIntoViewIfNeeded();
        await page.waitForTimeout(250);
        await page.screenshot({ path: path.join(dir, `pometki-${c.name}-en-${v.tag}.png`) });
      }
      await page.setViewportSize({ width: 1440, height: 900 });
    }
    // ручка итога отдаёт пометки только с ключом владельца
    const own = await request.get(`${BASE}/api/trial/${id}/mark?o=${OWN}`);
    expect(((await own.json()) as { summary: { notes: unknown[] } }).summary.notes).toHaveLength(c.count);
    expect((await request.get(`${BASE}/api/trial/${id}/mark?k=${k}`)).status()).toBe(404);
  });
}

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
  for (const q of ["", "?o=" + "Z".repeat(40), `?k=${k}`]) {                // план Этажей — только по ключу владельца
    expect((await request.get(`${BASE}/api/trial/${id}/plan${q}`)).status(), `plan${q}`).toBe(404);
  }
  for (const q of ["", "?o=" + "Z".repeat(40)]) {                             // лист — без ключа и с чужим ключом владельца нет
    expect((await request.get(`${BASE}/api/trial/${id}/sheet${q}`)).status(), `sheet${q}`).toBe(404);
  }
  // Лист загрузившему по СВОЕМУ ключу правки — карточка «номера комнат» на Э2 (кружки, f11780a7c): только исходная картинка
  expect((await request.get(`${BASE}/api/trial/${id}/sheet?k=${k}`)).status(), "sheet?k=свой").toBe(200);
  expect((await request.get(`${BASE}/api/trial/${id}/sheet?o=${OWN}`)).status()).toBe(200);
  const ok = await request.get(`${BASE}/try/${id}/check?o=${OWN}`);
  expect(ok.status()).toBe(200);
  expect(await mark(id)).toHaveLength(0);
});

// «Наложение» (T-20261130-nalozhenie-sluzh; владелец 30.11): лист и наш план в одном svg, ползунок прозрачности, на весь экран, комментарий → отметка `learn` «Наложение: …»;
// строка «Погрешность планировки» — с числом (TG 2505). Задание — как в С4 (лист и план одного масштаба).
test("Наложение: лист и план в одном svg, ползунок, на весь экран, комментарий → отметка «Наложение: …»; строка «Погрешность планировки» с числом", async ({ page, request }) => {
  await page.setExtraHTTPHeaders({ "x-forwarded-for": ip() });
  await page.goto(`${BASE}/try?lang=ru&o=${OWN}`);
  await page.locator('input[type="file"]').setInputFiles({ name: "plan-S4.jpg", mimeType: "image/jpeg", buffer: await fs.readFile(S4_SHEET) });
  await page.getByTestId("try-listing").evaluate((el, v) => { (el as HTMLInputElement).value = v; }, BEZ_RAZMEROV);
  await page.locator("form").getByRole("button", { name: "Построить 3D" }).click();
  await page.waitForURL(new RegExp(`/try/[A-Za-z0-9_-]{22}\\?k=`), { timeout: 15_000 });
  const id = new URL(page.url()).pathname.split("/").pop()!;
  const lease = await claim(request, id);
  const res = JSON.parse(await fs.readFile(S4_RESULT, "utf8")) as { panels: S4Panel[] } & Record<string, unknown>;
  await s4Bundle(request, lease, res.panels);
  const plan = JSON.parse(await fs.readFile(S4_PLAN, "utf8")) as { levels: { rooms: { area: number }[] }[] };
  const total = Math.round(plan.levels[0]!.rooms.reduce((a, r) => a + r.area, 0) * 10) / 10;
  const drawn = Math.round(total * 0.96 * 10) / 10;                                                // начерчено на 4 % меньше опоры
  const fin = await request.post(`${BASE}/api/trial/worker/result`, { headers: AUTH,
    data: { ...lease, result: { ...res, scale: { ...(res.scale as object), status: "area", areaM2: total, areaSrc: "text", devPct: -4, drawnM2: drawn, tier: "confirmed" }, etazhi: block("ready") }, spentUsd: 0.1 } });
  expect(fin.status(), await fin.text()).toBe(200);
  expect((await request.post(`${BASE}/api/trial/worker/${id}/plan`, { headers: AUTH, data: { id, plan } })).status()).toBe(200);
  await page.waitForURL(new RegExp(`/try/${id}/check\\?o=`), { timeout: 20_000 });

  await expect(page.getByTestId("check-deviation")).toHaveText(`Погрешность планировки: 4 % меньше (начерчено ${drawn.toLocaleString("ru-RU")} м², в объявлении ${total.toLocaleString("ru-RU")} м²).`);
  await expect(page.getByTestId("check-scale")).toContainText("Масштаб подтверждён");
  const svg = page.getByTestId("check-overlay-svg");
  await expect(svg).toBeVisible();
  await expect(svg.locator("image")).toHaveCount(1);                                                // лист
  expect(await svg.locator("line").count()).toBeGreaterThan(0);                                     // стены плана поверх листа
  expect(await svg.locator("polygon").count()).toBeGreaterThan(0);                                  // контуры комнат
  const planG = page.getByTestId("check-overlay-plan");
  await expect(planG).toHaveCSS("opacity", "0.6");
  await page.getByTestId("check-overlay-alpha").fill("30");
  await expect(planG).toHaveCSS("opacity", "0.3");
  await page.getByTestId("check-overlay").scrollIntoViewIfNeeded();
  await snap(page, "e-nalozhenie");
  await page.getByTestId("check-overlay-open").click();
  await expect(page.getByTestId("plan-zoom")).toBeVisible();
  await page.getByTestId("sheet-zoom-in").click();
  full = true; await snap(page, "e-nalozhenie-ves-ekran"); full = false;
  await page.getByTestId("sheet-zoom-close").click();
  await expect(page.getByTestId("plan-zoom")).toHaveCount(0);
  // комментарий к наложению: отметка `learn` с началом «Наложение: », страница остаётся на месте (в отличие от «Общего комментария»)
  await page.getByTestId("overlay-send").click();
  await expect(page.getByTestId("overlay-msg")).toContainText("Напишите");
  await page.getByTestId("overlay-comment").fill("стена кухни сдвинута вправо");
  await page.getByTestId("overlay-send").click();
  await expect(page.getByTestId("overlay-msg")).toContainText("Сохранено");
  expect(new URL(page.url()).pathname).toBe(`/try/${id}/check`);
  const rows = await mark(id);
  expect(rows.length).toBe(1);
  expect(rows[0]!.mark).toBe("learn");
  expect(rows[0]!.comment).toBe("Наложение: стена кухни сдвинута вправо");
});

// «Наложение» по найденному положению (T-20261202-6, ч. 1): в рамке панели лежит гомография `sheet.h` — страница кладёт план на лист по ней.
// Здесь h — растяжение в 1,5 раза вокруг начала рамки: первая стена плана (0,0 → 9,73 м) кончается в 1,5 × 973 см; без h — в 973 (тест выше).
test("Наложение: sheet.h в итоге → план на странице лежит по ней", async ({ page, request }) => {
  await page.setExtraHTTPHeaders({ "x-forwarded-for": ip() });
  await page.goto(`${BASE}/try?lang=ru&o=${OWN}`);
  await page.locator('input[type="file"]').setInputFiles({ name: "plan-S4.jpg", mimeType: "image/jpeg", buffer: await fs.readFile(S4_SHEET) });
  await page.getByTestId("try-listing").evaluate((el, v) => { (el as HTMLInputElement).value = v; }, BEZ_RAZMEROV);
  await page.locator("form").getByRole("button", { name: "Построить 3D" }).click();
  await page.waitForURL(new RegExp(`/try/[A-Za-z0-9_-]{22}\\?k=`), { timeout: 15_000 });
  const id = new URL(page.url()).pathname.split("/").pop()!;
  const lease = await claim(request, id);
  const res = JSON.parse(await fs.readFile(S4_RESULT, "utf8")) as { panels: (S4Panel & { sheet: { x0: number; y0: number; pxPerCm: number; h?: number[] } })[] } & Record<string, unknown>;
  const sh = res.panels[0]!.sheet, g = 1.5;
  const panels = res.panels.map((p) => ({ ...p, sheet: { ...p.sheet, h: [g * sh.pxPerCm, 0, sh.x0, 0, g * sh.pxPerCm, sh.y0, 0, 0, 1] } }));
  await s4Bundle(request, lease, panels);
  const plan = JSON.parse(await fs.readFile(S4_PLAN, "utf8")) as { levels: { rooms: { area: number }[] }[] };
  const fin = await request.post(`${BASE}/api/trial/worker/result`, { headers: AUTH, data: { ...lease, result: { ...res, panels, etazhi: block("ready") }, spentUsd: 0.1 } });
  expect(fin.status(), await fin.text()).toBe(200);
  expect((await request.post(`${BASE}/api/trial/worker/${id}/plan`, { headers: AUTH, data: { id, plan } })).status()).toBe(200);
  await page.waitForURL(new RegExp(`/try/${id}/check\\?o=`), { timeout: 20_000 });
  const first = page.getByTestId("check-overlay-svg").locator("line").first();
  await expect(first).toBeAttached();                                                                // горизонтальная линия svg без высоты — «видимой» для Playwright не считается
  expect(Number(await first.getAttribute("x2"))).toBeCloseTo(g * 973, 0);
});
