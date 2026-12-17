import { promises as fs } from "node:fs";
import { createHash } from "node:crypto";
import path from "node:path";
import { expect, test, type APIRequestContext, type Page, type Route } from "@playwright/test";
import postgres from "postgres";
import { trialDorabotkaIn, trialDorabotkaDeloIn } from "../contracts/trial-dorabotka";
import { TRIAL_DB, TRIAL_DORABOTKA_BASE, TRIAL_DORABOTKA_DEMO, TRIAL_ETAZHI_OWN_KEY, TRIAL_TOKEN } from "./trial-env";

// Z44 К7 + К7б «Поправить рамкой» («не жду»: после отправки сразу обычный экран с плашкой, готовый план подменяется сам, метка «Скорректированная планировка»):
// таб «Автоматом» на НАСТОЯЩЕЙ странице тура (`tools/scout/flat215-demo/index.html`, свой сервер с `TRIAL_DORABOTKA=1`, ключ агента `k`).
// Ручка `/api/trial/<id>/dorabotka` и поле `dorabotka` в статусе правок подменены (REMLAB_FAKE_AI=1; воркер правок — отдельный кусок): тело запроса проверяется
// схемой К0, ответы — по сценарию теста. Комментария у правки нет (владелец, TG 6550). Случаи: одна рамка, две, весь план, сбой, «Вернуть назад», предел (третья попытка отказана), «Принять».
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
/** Подменённая ручка правки: что пришло, в каком состоянии «правка», сколько осталось и какая версия тура «на сервере» (страница получает её при загрузке). */
type Stub = { sost: Sost; ostalos: number; asks: Record<string, unknown>[]; decisions: Record<string, unknown>[]; refuse: string | null; ver: number | null; base: number | null };
const newStub = (): Stub => ({ sost: "net", ostalos: 2, asks: [], decisions: [], refuse: null, ver: null, base: null });
const status = (s: Stub) => ({ ostalos: s.ostalos, sostoyanie: s.sost, versiya: s.ver ?? 1 });
/** Правка готова: на сервере новая версия тура, страница увидит её после перезагрузки. */
const finish = (s: Stub) => { s.ver = (s.base ?? 1) + 1; s.sost = "gotovo"; };

async function stubApi(page: Page, s: Stub) {
  // версию тура страница получает в HTML: после «готово» отдаём ту, что «на сервере» (настоящий воркер правок — отдельный кусок)
  await page.route(/\/try\/[^/]+\/tour\/?(\?|$)/, async (route: Route) => {
    if (route.request().resourceType() !== "document") return route.fallback();
    const r = await route.fetch();
    let html = await r.text();
    const m = /window\.__TOUR_VER=(\d+)/.exec(html);
    if (m) { s.base ??= Number(m[1]); s.ver ??= s.base; html = html.replace(m[0], `window.__TOUR_VER=${s.ver}`); }
    const headers = { ...r.headers() }; delete headers["content-length"]; delete headers["content-encoding"];
    await route.fulfill({ status: r.status(), headers, body: html });
  });
  await page.route("**/api/trial/*/dorabotka", async (route: Route) => {
    if (route.request().method() !== "POST") return route.fallback();
    const body = route.request().postDataJSON() as Record<string, unknown>;
    const json = (code: number, data: unknown) => route.fulfill({ status: code, contentType: "application/json", body: JSON.stringify(data) });
    if ("delo" in body) {
      expect(trialDorabotkaDeloIn.safeParse(body).success, JSON.stringify(body)).toBe(true);
      s.decisions.push(body);
      if (body.delo === "vernut") s.ver = s.base;
      if (body.delo === "otmenit") s.ostalos = Math.min(2, s.ostalos + 1);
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
const NOTE = "[data-z44r-note]";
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
/** Нарисовать рамку и отправить: страница сразу уходит из рисования на обычный экран проверки. */
async function sendOne(page: Page) {
  await toAuto(page);
  await drawFrame(page, [0.25, 0.25], [0.55, 0.55]);
  await page.locator('[data-z44r="send"]').click();
  await expect(page.locator(`${NOTE}[data-z44r-note="wait"]`)).toBeVisible();
}

async function snap(page: Page, name: string) {
  const dir = process.env.TRY_SNIMKI;
  if (!dir) return;
  await fs.mkdir(dir, { recursive: true });
  const keep = page.viewportSize()!;
  for (const v of VIEWS) {
    await page.setViewportSize({ width: v.width, height: v.height });
    await page.evaluate(() => {   // плашка стоит над схемой, ниже — сама схема: показываем верх блока плана
      const n = document.querySelector("[data-z44r-note]") as HTMLElement | null;
      const h = (n || document.querySelector("[data-z44-host]")) as HTMLElement | null;
      if (h) window.scrollBy(0, h.getBoundingClientRect().top - 90); else window.scrollTo(0, 0);
    });
    await page.waitForTimeout(350);
    await page.screenshot({ path: path.join(dir, `${name}-${v.tag}.png`) });
  }
  await page.setViewportSize(keep);
}

let job: { id: string; k: string };
test("готовое задание с планом открывается; до правки есть «Редактировать», рамок и плашки нет", async ({ page, request }) => {
  job = await ready(page, request);
  await stubApi(page, newStub());
  await openTour(page, job.id, job.k);
  await expect(page.locator(EDIT_OPEN)).toBeVisible();
  await expect(page.locator("[data-z44r-root]")).toHaveCount(0);
  await expect(page.locator(NOTE)).toHaveCount(0);
  await snap(page, "k7b-do-pravki");
});

test("не жду: отправил → сразу обычный экран с плашкой «Исправляем · 3–8 мин»; листаю (уход и возврат) → готово → план сам обновился, метка «Скорректированная планировка»", async ({ page }) => {
  const s = newStub();
  await stubApi(page, s);
  await openTour(page, job.id, job.k);
  await toAuto(page);
  await drawFrame(page, [0.25, 0.25], [0.55, 0.55]);
  await expect(frames(page)).toHaveCount(1);
  await page.locator('[data-z44r="send"]').click();
  // сразу: рисования нет, рамок нет, экран не заблокирован, малая плашка со ссылкой «Отменить»
  const note = page.locator(`${NOTE}[data-z44r-note="wait"]`);
  await expect(note).toContainText("Исправляем · 3–8 мин");
  await expect(note.locator('button[data-z44r="stop"]')).toHaveText("Отменить");
  await expect(page.locator("[data-z44r-root]")).toHaveCount(0);
  await expect(frames(page)).toHaveCount(0);
  await expect(page.locator(EDIT_OPEN)).toBeVisible();                       // обычный экран проверки: «Редактировать» снова на месте
  expect(s.asks).toHaveLength(1);
  const ask = s.asks[0] as { oblasti: { n: number; oblast_m: { x1: number; x2: number } }[]; k: string; baza: number };
  expect(ask.oblasti).toHaveLength(1);
  expect(ask.oblasti[0]!.oblast_m.x2).toBeGreaterThan(ask.oblasti[0]!.oblast_m.x1);
  expect(ask.k).toBe(job.k);
  expect(ask.baza).toBe(s.base);
  await snap(page, "k7b-ispravlyaem");
  // пока правка идёт, «Выделить рамкой» неактивна, счётчик — «Осталось 1 из 2»
  await page.locator(EDIT_OPEN).click();
  await page.locator('[data-z44-tab="a"]').click();
  await expect(page.locator('[data-z44r="draw"]')).toBeDisabled();
  await expect(page.locator('[data-z44r-err="busytab"]')).toContainText("ещё идёт");
  await expect(page.locator("[data-z44r-meter]")).toContainText("1 из 2");
  await snap(page, "k7b-ramka-zanyata");
  // листаю на другой лист и возвращаюсь: плашка на месте, ожидания нет
  await page.goto("about:blank");
  await page.goBack();
  await expect(page.locator(NOTE)).toContainText("Исправляем · 3–8 мин", { timeout: 20_000 });
  // правка готова: страница сама подменяет план (перезагрузка за новой версией) и ставит метку «Скорректированная планировка» с одной малой «Вернуть назад»
  await page.evaluate(() => { (window as unknown as { __k7b: number }).__k7b = 1; });
  finish(s);
  await expect.poll(() => page.evaluate(() => (window as unknown as { __k7b?: number }).__k7b ?? 0).catch(() => 0), { timeout: 25_000 }).toBe(0);   // страница перезагрузилась
  const label = page.locator(`${NOTE}[data-z44r-note="label"]`);
  await expect(label).toContainText("Скорректированная планировка", { timeout: 20_000 });
  await expect(label.locator('button[data-z44r="rev"]')).toHaveText("Вернуть назад");
  // «Сравнить», «Было | Стало» и «Принять» нет совсем (владелец, TG 6674)
  await expect(page.locator('[data-z44r="cmp"], [data-z44r-view], [data-z44r="ok"]')).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Сравнить|Принять/ })).toHaveCount(0);
  await snap(page, "k7b-gotovo-metka");
  // метка не пропадает от перезагрузки
  await page.reload();
  await expect(page.locator(`${NOTE}[data-z44r-note="label"]`)).toContainText("Скорректированная планировка", { timeout: 20_000 });
  await expect(page.locator("[data-z44r-meter]")).toHaveCount(0);             // счётчик — в режиме «Поправить рамкой»
  await expect(page.locator('[data-z44r="rev"]')).toBeEnabled();
  expect(s.decisions).toHaveLength(0);                                        // сами «принять» не шлём — К4 принимает при следующей правке
});

test("«Вернуть назад»: запрос vernut, метка снимается, страница снова на прежней версии", async ({ page }) => {
  const s = newStub();
  await stubApi(page, s);
  await openTour(page, job.id, job.k);
  await sendOne(page);
  finish(s);
  await expect(page.locator(`${NOTE}[data-z44r-note="label"]`)).toBeVisible({ timeout: 30_000 });
  await page.locator('[data-z44r="rev"]').click();
  await expect.poll(() => s.decisions.length).toBe(1);
  expect(s.decisions[0]).toMatchObject({ delo: "vernut", k: job.k });
  expect((s.decisions[0] as { request_id: string }).request_id).toBe((s.asks[0] as { request_id: string }).request_id);
  await page.waitForLoadState("load");
  await expect(page.locator(EDIT_OPEN)).toBeVisible({ timeout: 20_000 });
  await expect(page.locator(NOTE)).toHaveCount(0);
  await expect(page.locator('button[data-tcf-act="open"]')).toBeVisible();   // «Подтвердить планировку» на месте
});

test("«Отменить» в очереди: запрос otmenit, плашка уходит, правка возвращается", async ({ page }) => {
  const s = newStub();
  await stubApi(page, s);
  await openTour(page, job.id, job.k);
  await sendOne(page);
  expect(s.ostalos).toBe(1);
  await page.locator('button[data-z44r="stop"]').click();
  await expect.poll(() => s.decisions.length).toBe(1);
  expect(s.decisions[0]).toMatchObject({ delo: "otmenit" });
  await expect(page.locator(NOTE)).toHaveCount(0);
  await page.locator(EDIT_OPEN).click();
  await page.locator('[data-z44-tab="a"]').click();
  await expect(page.locator('[data-z44r="draw"]')).toBeEnabled();
  await expect(page.locator("[data-z44r-meter]")).toContainText("2 из 2");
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
  await expect(page.locator(`${NOTE}[data-z44r-note="wait"]`)).toBeVisible();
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

test("«Весь план»: одна область ves_plan, после отправки — плашка", async ({ page }) => {
  const s = newStub();
  await stubApi(page, s);
  await openTour(page, job.id, job.k);
  await toAuto(page);
  await page.locator('[data-z44r="whole"]').click();
  await expect(frames(page)).toHaveCount(0);
  await expect(page.locator('[data-z44r-chip="all"]')).toBeVisible();
  await snap(page, "ves-plan");
  await page.locator('[data-z44r="send"]').click();                       // комментарий не писали
  await expect(page.locator(`${NOTE}[data-z44r-note="wait"]`)).toBeVisible();
  expect(s.asks[0]).toMatchObject({ oblasti: [{ n: 1, uroven: null, oblast_m: "ves_plan" }] });
  expect(s.asks[0]).not.toHaveProperty("tekst");
});

test("сбой: «Не получилось — правка не потрачена. Можно попробовать ещё раз», «Закрыть» убирает плашку, снова можно рисовать", async ({ page }) => {
  const s = newStub();
  await stubApi(page, s);
  await openTour(page, job.id, job.k);
  await sendOne(page);
  s.sost = "sboj"; s.ostalos = 2;                                           // сбой правку не тратит
  const note = page.locator(`${NOTE}[data-z44r-note="sboj"]`);
  await expect(note).toContainText("Не получилось — правка не потрачена. Можно попробовать ещё раз", { timeout: 20_000 });
  await expect(note).not.toContainText(/sboj|failed|error/i);
  await snap(page, "k7b-sboj");
  await note.locator('button[data-z44r="hide"]').click();
  await expect(page.locator(NOTE)).toHaveCount(0);
  await page.locator(EDIT_OPEN).click();
  await page.locator('[data-z44-tab="a"]').click();
  await expect(page.locator('[data-z44r="draw"]')).toBeEnabled();
});

test("очередь: «В очереди · …» — не ошибка (отказ pozzhe и долгое ожидание), правка не потрачена", async ({ page }) => {
  const s = newStub();
  s.refuse = "pozzhe";
  await stubApi(page, s);
  await openTour(page, job.id, job.k);
  await toAuto(page);
  await drawFrame(page, [0.25, 0.25], [0.55, 0.55]);
  await page.locator('[data-z44r="send"]').click();
  await expect(page.locator('[data-z44r-err="pozzhe"]')).toContainText("В очереди ·");
  await expect(page.locator('[data-z44r-err="pozzhe"]')).toContainText("Правка не потрачена");
  await expect(page.locator('[role="alert"]')).toHaveCount(0);
  await expect(page.locator("[data-z44r-meter]")).toContainText("2 из 2");
  s.refuse = null;
  await page.locator('[data-z44r="send"]').click();
  await expect(page.locator(`${NOTE}[data-z44r-note="wait"]`)).toBeVisible();
  await page.evaluate(() => { (0, eval)("Z44R.since=Date.now()-3600000; z44rNoteRender()"); });   // ждём давно — «дольше обычного»
  await expect(page.locator(`${NOTE}[data-z44r-note="queued"]`)).toContainText("В очереди · дольше обычного, это не ошибка");
  await snap(page, "k7b-ochered");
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

test("предел: после двух правок третья отказана, на экране — «использованы все 2»", async ({ page }) => {
  const s = newStub();
  await stubApi(page, s);
  await openTour(page, job.id, job.k);
  for (let i = 0; i < 2; i++) {
    await sendOne(page);
    finish(s);
    await expect(page.locator(`${NOTE}[data-z44r-note="label"]`)).toBeVisible({ timeout: 30_000 });
    await page.locator('[data-z44r="rev"]').click();
    await expect.poll(() => s.decisions.length).toBe(i + 1);
    expect(s.decisions[i]).toMatchObject({ delo: "vernut" });
    await page.waitForLoadState("load");
    await expect(page.locator(EDIT_OPEN)).toBeVisible({ timeout: 20_000 });   // после решения страница перезагружена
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

test("английский: плашка и метка — без кириллицы; после перезагрузки правка «в работе» — снова плашка", async ({ page }) => {
  const s = newStub();
  await stubApi(page, s);
  await openTour(page, job.id, job.k, "en");
  await sendOne(page);
  await expect(page.locator(NOTE)).toContainText("Fixing · 3–8 min");
  expect(await page.locator(NOTE).innerText()).not.toMatch(/[А-Яа-я]/);
  await snap(page, "k7b-ispravlyaem-en");
  await page.reload();
  await expect(page.locator(`${NOTE}[data-z44r-note="wait"]`)).toBeVisible({ timeout: 20_000 });
  finish(s);
  const label = page.locator(`${NOTE}[data-z44r-note="label"]`);
  await expect(label).toContainText("Corrected layout", { timeout: 30_000 });
  expect(await label.innerText()).not.toMatch(/[А-Яа-я]/);
  await expect(label.locator('[data-z44r="rev"]')).toHaveText("Undo correction");
  await snap(page, "k7b-gotovo-en");
});

test("в оболочке сотни (страница в <object>, ссылка со staryj=1 и k): рамка, плашка «Исправляем», метка и «Вернуть назад» работают, k не теряется", async ({ page }) => {
  const s = newStub();
  await stubApi(page, s);
  await page.goto(`${BASE}/try`);
  await page.evaluate((src) => {
    const o = document.createElement("object");
    o.type = "text/html"; o.data = src; o.id = "z44-obj"; o.style.cssText = "width:1100px;height:900px;border:0";
    document.body.replaceChildren(o);
  }, `/try/${job.id}/tour?lang=ru&k=${job.k}&vkladka=plan&staryj=1#plan`);
  const inner = async () => {
    for (let i = 0; i < 100; i++) {
      const f = page.frames().find((x) => /\/tour/.test(x.url()) && x !== page.mainFrame());
      if (f) return f;
      await page.waitForTimeout(200);
    }
    throw new Error("страница в <object> не открылась: " + page.frames().map((x) => x.url()).join(" | "));
  };
  const f = await inner();
  await expect(f.locator(EDIT_OPEN)).toBeVisible({ timeout: 30_000 });
  await f.locator(EDIT_OPEN).click();
  await f.locator('[data-z44-tab="a"]').click();
  await expect(f.locator('[data-z44r-root="draw"]')).toBeVisible();
  const box = await f.evaluate(() => {
    const svg = document.querySelector("svg[data-tr-op-svg]") as SVGSVGElement;
    window.scrollBy(0, svg.getBoundingClientRect().top - 90);
    const m = svg.getScreenCTM()!;
    const w = (0, eval)("z44rBoxNow()") as { x1: number; y1: number; x2: number; y2: number };
    return { x: w.x1 * m.a + m.e, y: w.y1 * m.d + m.f, width: (w.x2 - w.x1) * m.a, height: (w.y2 - w.y1) * m.d };
  });
  const off = await page.locator("#z44-obj").boundingBox();
  const at = (p: [number, number]) => ({ x: off!.x + box.x + box.width * p[0], y: off!.y + box.y + box.height * p[1] });
  await page.mouse.move(at([0.25, 0.25]).x, at([0.25, 0.25]).y);
  await page.mouse.down();
  await page.mouse.move(at([0.4, 0.4]).x, at([0.4, 0.4]).y, { steps: 4 });
  await page.mouse.move(at([0.55, 0.55]).x, at([0.55, 0.55]).y, { steps: 4 });
  await page.mouse.up();
  await f.locator('[data-z44r="send"]').click();
  await expect(f.locator(`${NOTE}[data-z44r-note="wait"]`)).toContainText("Исправляем · 3–8 мин");
  expect((s.asks[0] as { k: string }).k).toBe(job.k);          // ключ из адреса страницы дошёл до запроса К0
  finish(s);
  await expect.poll(async () => (await inner()).locator(`${NOTE}[data-z44r-note="label"]`).count(), { timeout: 40_000 }).toBe(1);
  await expect((await inner()).locator('[data-z44r="rev"]')).toHaveText("Вернуть назад");
});
