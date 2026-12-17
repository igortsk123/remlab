import { promises as fs } from "node:fs";
import { createHash } from "node:crypto";
import path from "node:path";
import { expect, test, type APIRequestContext, type Page, type Route } from "@playwright/test";
import postgres from "postgres";
import { trialDorabotkaIn, trialDorabotkaDeloIn } from "../contracts/trial-dorabotka";
import { TRIAL_DB, TRIAL_DORABOTKA_BASE, TRIAL_DORABOTKA_DEMO, TRIAL_ETAZHI_OWN_KEY, TRIAL_TOKEN } from "./trial-env";

// Z44 К7 «Поправить рамкой»: таб «Автоматом» на НАСТОЯЩЕЙ странице тура (`tools/scout/flat215-demo/index.html`, свой сервер с `TRIAL_DORABOTKA=1`, ключ агента `k`).
// Ручка `/api/trial/<id>/dorabotka` и поле `dorabotka` в статусе правок подменены (REMLAB_FAKE_AI=1; воркер правок — отдельный кусок): тело запроса проверяется
// схемой К0, ответы — по сценарию теста. Комментария у правки нет (владелец, TG 6550). Случаи: одна рамка, две, весь план, сбой, «Вернуть», предел (третья попытка отказана), «Принять».
// Снимки 1280×800 и 375×667 — при заданной TRY_SNIMKI (папка). Ключ в кадры не попадает (адресной строки в кадре нет). Без TEST_DATABASE_URL — пропуск.
test.skip(!TRIAL_DB, "нужна TEST_DATABASE_URL");
test.describe.configure({ mode: "serial" });

const BASE = TRIAL_DORABOTKA_BASE;
const OWN = TRIAL_ETAZHI_OWN_KEY;
const FIXTURE = path.join(process.cwd(), "tests/fixtures/trial-result-A.json");
const SHEET = path.join(process.cwd(), "tests/fixtures/trial-ask-sheet.jpg");
const PLAN = path.join(process.cwd(), "tests/fixtures/trial-plan-clean.json");
const AUTH = { Authorization: `Bearer ${TRIAL_TOKEN}` };
// К0 основы ещё требует `tekst` (убирает К4): страница его не шлёт, годится и «как есть», и с пустым
const okK0 = (b: unknown): boolean => trialDorabotkaIn.safeParse(b).success || trialDorabotkaIn.safeParse({ ...(b as object), tekst: "" }).success;
const VIEWS = [{ tag: "1280x800", width: 1280, height: 800 }, { tag: "375x667", width: 375, height: 667 }];
let pg: ReturnType<typeof postgres>;

test.beforeAll(async () => {
  // витрина: фикстура (манифест страницы) + НАСТОЯЩИЙ index.html — сервер закрепляет её за заданием при публикации
  const demo = path.join(process.cwd(), TRIAL_DORABOTKA_DEMO);
  await fs.rm(demo, { recursive: true, force: true });
  await fs.cp(path.join(process.cwd(), "tests/fixtures/trial-demo"), demo, { recursive: true });
  await fs.copyFile(path.join(process.cwd(), "tools/scout/flat215-demo/index.html"), path.join(demo, "index.html"));
  pg = postgres(TRIAL_DB!, { max: 2, onnotice: () => undefined });
  const dir = path.join(process.cwd(), "db/init");
  await pg.begin(async (tx) => {
    await tx`select pg_advisory_xact_lock(2026110999)`;
    for (const f of (await fs.readdir(dir)).filter((n) => /^\d{3}-.*\.sql$/.test(n)).sort()) await tx.unsafe(await fs.readFile(path.join(dir, f), "utf8"));
  });
  await pg`update trial_jobs set status = 'cancelled', finished_at = now(), lease_until = null where status in ('queued', 'running')`;
});
test.afterAll(async () => { await pg?.end(); });

const ip = () => `10.12.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}`;
type Lease = { id: string; attempt: number; leaseToken: string };

async function upload(page: Page): Promise<{ id: string; k: string }> {
  await page.setExtraHTTPHeaders({ "x-forwarded-for": ip() });
  await page.goto(`${BASE}/try?lang=ru&o=${OWN}`);
  await page.locator('input[type="file"]').setInputFiles({ name: "plan-Z.jpg", mimeType: "image/jpeg", buffer: await fs.readFile(SHEET) });
  await page.getByTestId("try-listing").evaluate((el, v) => { (el as HTMLInputElement).value = v; }, "без размеров");
  await page.locator("form").getByRole("button", { name: "Построить 3D" }).click();
  await page.waitForURL(new RegExp(`/try/[A-Za-z0-9_-]{22}\\?k=[A-Za-z0-9_-]{22}&lang=ru&o=${OWN}$`), { timeout: 15_000 });
  const u = new URL(page.url());
  return { id: u.pathname.split("/").pop()!, k: u.searchParams.get("k")! };
}

async function claim(api: APIRequestContext, id: string): Promise<Lease> {
  const r = await api.post(`${BASE}/api/trial/worker/claim`, { headers: AUTH, data: { workerId: "e2e-dorabotka", version: "e2e" } });
  expect(r.status()).toBe(200);
  const { job } = (await r.json()) as { job: { id: string; attempt: number; leaseToken: string } | null };
  expect(job?.id).toBe(id);
  return { id, attempt: job!.attempt, leaseToken: job!.leaseToken };
}

/** Готовое задание с планом: claim → план Этажей → результат (как у `trial-etazhi.spec.ts`). */
async function ready(page: Page, request: APIRequestContext): Promise<{ id: string; k: string }> {
  const { id, k } = await upload(page);
  const lease = await claim(request, id);
  const geo = { w: 400, d: 300, title: "Гостиная", openings: [], radiators: [] };
  const panels = (JSON.parse(await fs.readFile(FIXTURE, "utf8")) as { panels: unknown[] }).panels;
  const bundle = JSON.stringify({ trial: { job_id: id, scale: "not_verified", panels }, room: geo, rooms_geo: { living: geo },
    apartment_rooms: [{ id: "living", furniture_state: "awaiting_check", furniture_text: "Size may be approximate." }],
    variants: [{ id: "trial-living", room_id: "living", style: "scandi", items: [], pending: false, furniture_state: "awaiting_check" }],
    feeds: {}, rules: {}, quiz: { questions: [{ id: "style" }] } });
  const pub = await request.post(`${BASE}/api/trial/worker/bundle`, { headers: AUTH, data: { ...lease, bundle, sha256: createHash("sha256").update(bundle).digest("hex") } });
  expect(pub.status(), await pub.text()).toBe(200);
  const plan = JSON.parse(await fs.readFile(PLAN, "utf8")) as unknown;
  const p = await request.post(`${BASE}/api/trial/worker/${id}/plan`, { headers: AUTH, data: { id, plan } });
  expect(p.status(), await p.text()).toBe(200);
  const base = JSON.parse(await fs.readFile(FIXTURE, "utf8")) as Record<string, unknown>;
  const etazhi = { reader: "etazhi", snapshot: { name: "20261217-0400", sha256: "cc572784ba580ec4c9a20e99148cf495d86f1b186b18126544f0f38843580ddc", date: "17.12.2026 04:00" }, verdict: "ready", verdictText: "Все комнаты сошлись с листом", rules: [], scale: { status: "area", lin: 0.02 }, sheetSha: "0123456789abcdef", readAt: "2026-12-17T04:00:00Z" };
  const result = { ...base, scale: { ...(base.scale as object), status: "area", lin: 0.02 }, etazhi };
  const r = await request.post(`${BASE}/api/trial/worker/result`, { headers: AUTH, data: { ...lease, result, spentUsd: 0.1 } });
  expect(r.status(), await r.text()).toBe(200);
  return { id, k };
}

type Sost = "net" | "ochered" | "idet" | "gotovo" | "sboj";
/** Подменённая ручка правки: что пришло, в каком состоянии «правка» и сколько осталось. */
type Stub = { sost: Sost; ostalos: number; asks: Record<string, unknown>[]; decisions: Record<string, unknown>[]; refuse: string | null; slow: number };
const newStub = (): Stub => ({ sost: "net", ostalos: 2, asks: [], decisions: [], refuse: null, slow: 0 });
const status = (s: Stub) => ({ ostalos: s.ostalos, sostoyanie: s.sost, versiya: 1 });

async function stubApi(page: Page, s: Stub) {
  await page.route("**/api/trial/*/dorabotka", async (route: Route) => {
    if (route.request().method() !== "POST") return route.fallback();
    const body = route.request().postDataJSON() as Record<string, unknown>;
    const json = (code: number, data: unknown) => route.fulfill({ status: code, contentType: "application/json", body: JSON.stringify(data) });
    if ("delo" in body) {
      expect(trialDorabotkaDeloIn.safeParse(body).success, JSON.stringify(body)).toBe(true);
      s.decisions.push(body);
      s.sost = "net";
      return json(200, { ok: true, repeated: false, nomer: 1, dorabotka: status(s) });
    }
    expect(okK0(body), JSON.stringify(body)).toBe(true);   // тело — строго по К0, текста человека нет (TG 6550)
    if (s.refuse) return json(s.refuse === "limit" ? 429 : 409, { ok: false, error: s.refuse });
    s.asks.push(body);
    s.ostalos = Math.max(0, s.ostalos - 1);
    s.sost = "ochered";
    return json(202, { ok: true, repeated: false, nomer: s.asks.length, dorabotka: status(s) });
  });
  await page.route("**/api/trial/*/edits*", async (route: Route) => {
    try {
      const r = await route.fetch();
      const j = (await r.json().catch(() => ({}))) as Record<string, unknown>;
      await route.fulfill({ response: r, json: { ...j, dorabotka: status(s) } });
    } catch { /* тест кончился, страница закрыта — запрос статуса уже не нужен */ }
  });
}

async function openTour(page: Page, id: string, k: string, lang = "ru") {
  const bad: string[] = [];
  page.on("pageerror", (e) => bad.push(`pageerror: ${e.message}`));
  page.on("console", (m) => { if (m.type() === "error") bad.push(`console: ${m.text()}`); });
  page.on("response", (r) => { if (r.status() >= 400) bad.push(`${r.status()} ${r.url()}`); });
  await page.goto(`${BASE}/try/${id}/tour/?k=${k}&lang=${lang}&vkladka=plan&staryj=1#plan`);
  try {
    await expect(page.locator("#flatRooms .tr-op-wrap, #flatRooms svg").first()).toBeVisible({ timeout: 20_000 });
  } catch (e) {
    throw new Error(`${(e as Error).message}\nURL: ${page.url().replace(/k=[A-Za-z0-9_-]{22}/, "k=…")}\nbody: ${(await page.locator("body").innerText()).slice(0, 300)}\n${bad.join("\n")}`);
  }
}
const EDIT_OPEN = 'button[data-tr-op="open"]';
async function toAuto(page: Page) {
  await page.locator(EDIT_OPEN).click();
  await page.locator('[data-z44-tab="a"]').click();
  await expect(page.locator('[data-z44r-root="draw"]')).toBeVisible();
}
/** Рамка мышью/пальцем: доли границ ПЛАНА (по бокам схемы — пустое поле) (x1,y1)→(x2,y2); границы — те же, что у страницы (`z44rBoxNow`, метры → пиксели). */
async function drawFrame(page: Page, a: [number, number], b: [number, number]) {
  const box = await page.evaluate(() => {
    const svg = document.querySelector("svg[data-tr-op-svg]") as SVGSVGElement;
    window.scrollBy(0, svg.getBoundingClientRect().top - 90);   // схема — под липкую шапку страницы, иначе нажатие уходит в неё
    const m = svg.getScreenCTM()!;
    const w = (0, eval)("z44rBoxNow()") as { x1: number; y1: number; x2: number; y2: number };
    return { x: w.x1 * m.a + m.e, y: w.y1 * m.d + m.f, width: (w.x2 - w.x1) * m.a, height: (w.y2 - w.y1) * m.d };
  });
  const at = (p: [number, number]) => ({ x: box.x + box.width * p[0], y: box.y + box.height * p[1] });
  await page.mouse.move(at(a).x, at(a).y);
  await page.mouse.down();
  await page.mouse.move((at(a).x + at(b).x) / 2, (at(a).y + at(b).y) / 2, { steps: 4 });
  await page.mouse.move(at(b).x, at(b).y, { steps: 4 });
  await page.mouse.up();
}
const frames = (page: Page) => page.locator("[data-z44r-layer] rect[data-z44r-frame]");

async function snap(page: Page, name: string) {
  const dir = process.env.TRY_SNIMKI;
  if (!dir) return;
  await fs.mkdir(dir, { recursive: true });
  const keep = page.viewportSize()!;
  for (const v of VIEWS) {
    await page.setViewportSize({ width: v.width, height: v.height });
    await page.evaluate(() => {   // низ блока рамок — у нижнего края кадра: схема и панель под ней (ожидание, «Принять», счётчик) видны вместе
      const h = document.querySelector("[data-z44-host]") as HTMLElement | null;
      if (h) window.scrollBy(0, h.getBoundingClientRect().bottom - window.innerHeight + 16); else window.scrollTo(0, 0);
    });
    await page.waitForTimeout(350);
    await page.screenshot({ path: path.join(dir, `${name}-${v.tag}.png`) });
  }
  await page.setViewportSize(keep);
}

let job: { id: string; k: string };
test("готовое задание с планом открывается; до правки есть «Редактировать», рамок нет", async ({ page, request }) => {
  job = await ready(page, request);
  await stubApi(page, newStub());
  await openTour(page, job.id, job.k);
  await expect(page.locator(EDIT_OPEN)).toBeVisible();
  await expect(page.locator("[data-z44r-root]")).toHaveCount(0);
  await snap(page, "k6-do-pravki");
});

test("рамка рисуется мышью, у неё номер и ×; тело запроса — по К0; ожидание «Исправляем · 3–8 мин»; «Принять»", async ({ page }) => {
  const s = newStub();
  await stubApi(page, s);
  await openTour(page, job.id, job.k);
  await page.locator(EDIT_OPEN).click();
  await snap(page, "k6-vruchnuyu");
  await page.locator('[data-z44-tab="a"]').click();
  await expect(page.locator('[data-z44r-root="draw"]')).toBeVisible();
  await expect(page.locator('[data-z44r="send"]')).toBeDisabled();
  await snap(page, "k6-avtomatom");
  await drawFrame(page, [0.25, 0.25], [0.55, 0.55]);
  await expect(frames(page)).toHaveCount(1);
  await expect(page.locator('[data-z44r-chip="1"]')).toBeVisible();
  await expect(page.locator('[data-z44r="send"]')).toBeEnabled();
  await snap(page, "ramka-odna");
  await expect(page.locator("[data-z44r-meter]")).toContainText("2 из 2");
  await page.locator('[data-z44r="send"]').click();
  await expect(page.locator("[data-z44r-wait]")).toContainText("Исправляем · 3–8 мин");
  await expect(page.locator("[data-z44r-wait]")).toContainText("Страницу можно закрыть");
  await expect(page.locator("[data-z44r-root=wait] button")).toHaveCount(0);   // системе ничего отвечать не нужно
  await expect(page.locator("[data-z44r-meter]")).toContainText("1 из 2");
  expect(s.asks).toHaveLength(1);
  const ask = s.asks[0] as { oblasti: { n: number; oblast_m: { x1: number; x2: number } }[]; k: string };
  expect(ask.oblasti).toHaveLength(1);
  expect(ask.oblasti[0]!.oblast_m.x2).toBeGreaterThan(ask.oblasti[0]!.oblast_m.x1);
  expect(ask.k).toBe(job.k);
  await snap(page, "ozhidanie");
  s.sost = "gotovo";                                                     // правка готова: статус — из опроса правок
  await expect(page.locator("[data-z44r-view]")).toBeVisible({ timeout: 15_000 });
  await expect(page.locator("[data-z44r-view]")).toContainText("Было");
  await expect(page.locator("[data-z44r-view]")).toContainText("Стало");
  await expect(page.locator("[data-z44r-view] svg")).toHaveCount(2);
  await snap(page, "bylo-stalo");
  await page.locator('[data-z44r="ok"]').click();
  await expect.poll(() => s.decisions.length).toBe(1);
  expect(s.decisions[0]).toMatchObject({ delo: "prinyat", k: job.k });
  expect((s.decisions[0] as { request_id: string }).request_id).toBe((s.asks[0] as { request_id: string }).request_id);
});

test("две рамки с номерами; × убирает рамку, номер второй держится; «Отправить на исправление» без рамок выключена", async ({ page }) => {
  const s = newStub();
  await stubApi(page, s);
  await openTour(page, job.id, job.k);
  await toAuto(page);
  await drawFrame(page, [0.1, 0.1], [0.35, 0.4]);
  await expect(frames(page)).toHaveCount(1);
  await page.locator('[data-z44r="draw"]').click();
  await drawFrame(page, [0.55, 0.5], [0.9, 0.85]);
  await expect(frames(page)).toHaveCount(2);
  await snap(page, "ramki-dve");
  await page.locator('[data-z44r="del"][data-n="1"]').click();
  await expect(frames(page)).toHaveCount(1);
  await expect(page.locator('[data-z44r-chip="2"]')).toBeVisible();
  await page.locator('[data-z44r="del"][data-n="2"]').click();
  await expect(frames(page)).toHaveCount(0);
  await expect(page.locator('[data-z44r="send"]')).toBeDisabled();
  await drawFrame(page, [0.1, 0.1], [0.35, 0.4]);
  await drawFrame(page, [0.55, 0.5], [0.9, 0.85]);
  await page.locator('[data-z44r="send"]').click();
  await expect(page.locator("[data-z44r-wait]")).toBeVisible();
  const ask = s.asks[0] as { oblasti: { n: number }[] };
  expect(ask.oblasti.map((o) => o.n)).toEqual([1, 2]);
});

test("не больше пяти рамок: шестая не рисуется, «+ Рамка» выключена", async ({ page }) => {
  await stubApi(page, newStub());
  await openTour(page, job.id, job.k);
  await toAuto(page);
  const cells: [[number, number], [number, number]][] = [
    [[0.05, 0.05], [0.3, 0.3]], [[0.4, 0.05], [0.65, 0.3]], [[0.7, 0.05], [0.95, 0.3]], [[0.05, 0.6], [0.3, 0.9]], [[0.4, 0.6], [0.65, 0.9]], [[0.7, 0.6], [0.95, 0.9]],
  ];
  for (const [a, b] of cells) await drawFrame(page, a, b);
  await expect(frames(page)).toHaveCount(5);
  await expect(page.locator('[data-z44r="draw"]')).toBeDisabled();
  await snap(page, "ramok-pyat");
});

test("«Весь план»: одна область ves_plan", async ({ page }) => {
  const s = newStub();
  await stubApi(page, s);
  await openTour(page, job.id, job.k);
  await toAuto(page);
  await page.locator('[data-z44r="whole"]').click();
  await expect(frames(page)).toHaveCount(0);
  await expect(page.locator('[data-z44r-chip="all"]')).toBeVisible();
  await snap(page, "ves-plan");
  await page.locator('[data-z44r="send"]').click();                       // комментарий не писали
  await expect(page.locator("[data-z44r-wait]")).toBeVisible();
  expect(s.asks[0]).toMatchObject({ oblasti: [{ n: 1, uroven: null, oblast_m: "ves_plan" }] });
  expect(s.asks[0]).not.toHaveProperty("tekst");
});

test("сбой: понятная причина по-русски, план прежний, «Выделить заново» ведёт к рамкам", async ({ page }) => {
  const s = newStub();
  await stubApi(page, s);
  await openTour(page, job.id, job.k);
  await toAuto(page);
  await drawFrame(page, [0.25, 0.25], [0.55, 0.55]);
  await page.locator('[data-z44r="send"]').click();
  await expect(page.locator("[data-z44r-wait]")).toBeVisible();
  s.sost = "sboj";
  await expect(page.locator('[data-z44r-err="failed"]')).toContainText("Не получилось исправить: план остался прежним.", { timeout: 15_000 });
  await expect(page.locator("[data-z44r-err]")).not.toContainText(/sboj|failed|error/i);
  await snap(page, "sboj");
  await page.locator('[data-z44r="again"]').click();
  await expect(page.locator('[data-z44r-root="draw"]')).toBeVisible();
});

test("отказ «занято» — понятный текст, правка не потрачена; рамки остаются", async ({ page }) => {
  const s = newStub();
  s.refuse = "busy";
  await stubApi(page, s);
  await openTour(page, job.id, job.k);
  await toAuto(page);
  await drawFrame(page, [0.25, 0.25], [0.55, 0.55]);
  await page.locator('[data-z44r="send"]').click();
  await expect(page.locator('[data-z44r-err="busy"]')).toContainText("Предыдущая правка ещё идёт");
  await expect(page.locator("[data-z44r-meter]")).toContainText("2 из 2");
});

test("«Вернуть» и предел: после двух правок третья отказана, на экране — «использованы все 2»", async ({ page }) => {
  const s = newStub();
  await stubApi(page, s);
  await openTour(page, job.id, job.k);
  for (let i = 0; i < 2; i++) {
    await toAuto(page);
    await drawFrame(page, [0.25, 0.25], [0.55, 0.55]);
    await page.locator('[data-z44r="send"]').click();
    await expect(page.locator("[data-z44r-wait]")).toBeVisible();
    s.sost = "gotovo";
    await expect(page.locator("[data-z44r-view]")).toBeVisible({ timeout: 15_000 });
    if (i === 0) await snap(page, "bylo-stalo-vernut");
    await page.locator('[data-z44r="rev"]').click();
    await expect.poll(() => s.decisions.length).toBe(i + 1);
    expect(s.decisions[i]).toMatchObject({ delo: "vernut" });
    await page.waitForLoadState("load");
    await expect(page.locator(EDIT_OPEN)).toBeVisible({ timeout: 15_000 });   // после решения страница перезагружена
  }
  expect(s.ostalos).toBe(0);
  await page.locator(EDIT_OPEN).click();
  await page.locator('[data-z44-tab="a"]').click();
  await expect(page.locator('[data-z44r-err="limit"]')).toContainText("использованы все 2");
  await drawFrame(page, [0.25, 0.25], [0.55, 0.55]);
  await expect(page.locator('[data-z44r="send"]')).toBeDisabled();
  await snap(page, "predel");
  // и если запрос всё же ушёл — отказ сервера показан тем же текстом
  s.refuse = "limit";
  s.ostalos = 1;
  await page.reload();
  await page.locator(EDIT_OPEN).click();
  await page.locator('[data-z44-tab="a"]').click();
  await drawFrame(page, [0.25, 0.25], [0.55, 0.55]);
  await page.locator('[data-z44r="send"]').click();
  await expect(page.locator('[data-z44r-err="limit"]')).toBeVisible();
  expect(s.asks).toHaveLength(2);
});

test("после перезагрузки страницы правка «в работе» — снова экран ожидания; английский — без кириллицы", async ({ page }) => {
  const s = newStub();
  await stubApi(page, s);
  await openTour(page, job.id, job.k, "en");
  await toAuto(page);
  await drawFrame(page, [0.25, 0.25], [0.55, 0.55]);
  await page.locator('[data-z44r="send"]').click();
  await expect(page.locator("[data-z44r-wait]")).toContainText("Fixing · 3–8 min");
  await page.reload();
  await expect(page.locator("[data-z44r-wait]")).toBeVisible({ timeout: 20_000 });
  expect(await page.locator("[data-z44r-root]").innerText()).not.toMatch(/[А-Яа-я]/);
  await snap(page, "ozhidanie-en");
});
