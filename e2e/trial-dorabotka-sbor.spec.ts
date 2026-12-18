import { promises as fs } from "node:fs";
import { createHash } from "node:crypto";
import path from "node:path";
import { expect, test, type APIRequestContext, type Frame, type Page } from "@playwright/test";
import postgres from "postgres";
import { TRIAL_DB, TRIAL_DORABOTKA_BASE, TRIAL_DORABOTKA_DEMO, TRIAL_ETAZHI_OWN_KEY, TRIAL_TOKEN } from "./trial-env";

// Z44 К12: сквозной прогон «Поправить рамкой» на НАСТОЯЩИХ ручках сборки z44-sbor (К0 запрос, К4б «выбрать версию», К13 «Планировка некорректна», К10 транспорт воркера)
// и НАСТОЯЩЕЙ странице тура: ни одного page.route. Подменён только воркер правки (модель не запускается): заглушка берёт строку очереди через настоящие
// claim → GET oblast/base → POST zhurnal → POST publish с заранее заготовленным результатом (из плана убран один проём) либо шлёт fail с кодом сбоя.
// Свой сервер с TRIAL_DORABOTKA=1 (порт 3003) на своей БД (TEST_DATABASE_URL). Кадры 1280×800 и 375×667 — при заданной TRY_SNIMKI. Запускать одним файлом (workers=1):
// claim берёт любую очередь базы. Без TEST_DATABASE_URL — пропуск.
test.skip(!TRIAL_DB, "нужна TEST_DATABASE_URL");
test.describe.configure({ mode: "serial", timeout: 120_000 });

const BASE = TRIAL_DORABOTKA_BASE;
const OWN = TRIAL_ETAZHI_OWN_KEY;
const FIXTURE = path.join(process.cwd(), "tests/fixtures/trial-result-A.json");
const SHEET = path.join(process.cwd(), "tests/fixtures/trial-ask-sheet.jpg");
const PLAN = path.join(process.cwd(), "tests/fixtures/trial-plan-clean.json");
const AUTH = { Authorization: `Bearer ${TRIAL_TOKEN}` };
const VIEWS = [{ tag: "1280x800", width: 1280, height: 800 }, { tag: "375x667", width: 375, height: 667 }];
let pg: ReturnType<typeof postgres>;

test.beforeAll(async () => {
  const demo = path.join(process.cwd(), TRIAL_DORABOTKA_DEMO);
  await fs.rm(demo, { recursive: true, force: true });
  await fs.cp(path.join(process.cwd(), "tests/fixtures/trial-demo"), demo, { recursive: true });
  await fs.copyFile(process.env.K12_INDEX || path.join(process.cwd(), "tools/scout/flat215-demo/index.html"), path.join(demo, "index.html"));
  pg = postgres(TRIAL_DB!, { max: 2, onnotice: () => undefined });
  const dir = path.join(process.cwd(), "db/init");
  await pg.begin(async (tx) => {
    await tx`select pg_advisory_xact_lock(2026110999)`;
    for (const f of (await fs.readdir(dir)).filter((n) => /^\d{3}-.*\.sql$/.test(n)).sort()) await tx.unsafe(await fs.readFile(path.join(dir, f), "utf8"));
  });
  await pg`update trial_jobs set status = 'cancelled', finished_at = now(), lease_until = null where status in ('queued', 'running')`;
  await pg`update trial_rebuilds set status = 'failed', error_code = 'cancelled', finished_at = now(), lease_until = null where status in ('queued', 'running')`;
});
test.afterAll(async () => { await pg?.end(); });

const ip = () => `10.13.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}`;
type Lease = { id: string; attempt: number; leaseToken: string };
const sha = (b: string | Buffer) => createHash("sha256").update(b).digest("hex");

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

async function claimJob(api: APIRequestContext, id: string): Promise<Lease> {
  const r = await api.post(`${BASE}/api/trial/worker/claim`, { headers: AUTH, data: { workerId: "e2e-k12", version: "e2e" } });
  expect(r.status()).toBe(200);
  const { job } = (await r.json()) as { job: { id: string; attempt: number; leaseToken: string } | null };
  expect(job?.id).toBe(id);
  return { id, attempt: job!.attempt, leaseToken: job!.leaseToken };
}

/** Готовое задание с планом: claim → bundle → план Этажей → результат. */
async function ready(page: Page, request: APIRequestContext, fx = { result: FIXTURE, plan: PLAN }): Promise<{ id: string; k: string }> {
  const { id, k } = await upload(page);
  const lease = await claimJob(request, id);
  const geo = { w: 400, d: 300, title: "Гостиная", openings: [], radiators: [] };
  const panels = (JSON.parse(await fs.readFile(fx.result, "utf8")) as { panels: unknown[] }).panels;
  const bundle = JSON.stringify({ trial: { job_id: id, scale: "not_verified", panels }, room: geo, rooms_geo: { living: geo },
    apartment_rooms: [{ id: "living", furniture_state: "awaiting_check", furniture_text: "Size may be approximate." }],
    variants: [{ id: "trial-living", room_id: "living", style: "scandi", items: [], pending: false, furniture_state: "awaiting_check" }],
    feeds: {}, rules: {}, quiz: { questions: [{ id: "style" }] } });
  const pub = await request.post(`${BASE}/api/trial/worker/bundle`, { headers: AUTH, data: { ...lease, bundle, sha256: sha(bundle) } });
  expect(pub.status(), await pub.text()).toBe(200);
  const plan = JSON.parse(await fs.readFile(fx.plan, "utf8")) as unknown;
  const p = await request.post(`${BASE}/api/trial/worker/${id}/plan`, { headers: AUTH, data: { id, plan } });
  expect(p.status(), await p.text()).toBe(200);
  const base = JSON.parse(await fs.readFile(fx.result, "utf8")) as Record<string, unknown>;
  const etazhi = { reader: "etazhi", snapshot: { name: "20261217-0400", sha256: "cc572784ba580ec4c9a20e99148cf495d86f1b186b18126544f0f38843580ddc", date: "17.12.2026 04:00" }, verdict: "ready", verdictText: "Все комнаты сошлись с листом", rules: [], scale: { status: "area", lin: 0.02 }, sheetSha: "0123456789abcdef", readAt: "2026-12-17T04:00:00Z" };
  const result = { ...base, scale: { ...(base.scale as object), status: "area", lin: 0.02 }, etazhi };
  const r = await request.post(`${BASE}/api/trial/worker/result`, { headers: AUTH, data: { ...lease, result, spentUsd: 0.1 } });
  expect(r.status(), await r.text()).toBe(200);
  // Открытая страница результата по ссылке владельца сама уходит на «Страницу проверки» (TrialResult: location.replace) — ждём, чтобы этот переход не перебил следующий goto.
  await page.waitForURL(new RegExp(`/try/${id}/check\\?o=`), { timeout: 40_000 });
  return { id, k };
}

/** Заглушка воркера правки: настоящий claim строки `oblast` → GET oblast/base → журнал К3 → publish (или fail). Модель не зовётся. */
async function workerOblast(api: APIRequestContext, id: string, failCode?: string): Promise<{ nomer: number; version?: number }> {
  let rb: { id: string; attempt: number; leaseToken: string; jobId: string; kind: string; oblast: { nomer: number; oblasti: unknown; bazaVersion: number } } | null = null;
  for (let i = 0; i < 80 && !rb; i++) {
    const r = await api.post(`${BASE}/api/trial/worker/claim`, { headers: AUTH, data: { workerId: "e2e-k12", version: "e2e", rebuilds: true, oblast: true } });
    expect(r.status()).toBe(200);
    rb = ((await r.json()) as { rebuild: typeof rb }).rebuild;
    if (!rb) await new Promise((ok) => setTimeout(ok, 250));
  }
  expect(rb, "строка очереди oblast не появилась").not.toBeNull();
  expect([rb!.kind, rb!.jobId]).toEqual(["oblast", id]);
  const lease: Lease = { id: rb!.id, attempt: rb!.attempt, leaseToken: rb!.leaseToken };
  const lh = { ...AUTH, "x-trial-attempt": String(lease.attempt), "x-trial-lease": lease.leaseToken };
  const nomer = rb!.oblast.nomer;
  if (failCode) {
    const f = await api.post(`${BASE}/api/trial/worker/rebuild/fail`, { headers: AUTH, data: { ...lease, code: failCode, retryable: false, detail: "e2e К12" } });
    expect(f.status(), await f.text()).toBe(200);
    return { nomer };
  }
  const inp = await api.get(`${BASE}/api/trial/worker/rebuild/${lease.id}/oblast`, { headers: lh });
  expect(inp.status(), await inp.text()).toBe(200);
  const input = (await inp.json()) as { plan: { levels: { openings: unknown[] }[] }; nomer: number; bazaVersion: number };
  const bs = await api.get(`${BASE}/api/trial/worker/rebuild/${lease.id}/base`, { headers: lh });
  expect(bs.status()).toBe(200);
  const bundle = await bs.text();
  const plan = structuredClone(input.plan);
  plan.levels[0]!.openings = plan.levels[0]!.openings.slice(0, -1);        // результат-заглушка: из плана убран один проём — версии различимы
  const part = (n: string, t: string) => [n, Buffer.from(t)] as const;
  const f = Object.fromEntries([
    part("01-foto-lista.png", "png"), part("02-vektor-do.json", JSON.stringify(input.plan)), part("03-ramki.json", JSON.stringify(rb!.oblast.oblasti)),
    part("04-kommentarij.txt", ""), part("05-prompt.txt", "e2e К12: модель не запускалась"), part("06-otvet-modeli.txt", "заглушка"),
    part("07-vektor-posle.json", JSON.stringify(plan)), part("07-otchet-sliyaniya.json", "{}"), part("08-meta.json", JSON.stringify({ itog: "e2e" })),
  ]);
  const sostav = Buffer.from(JSON.stringify({ nomer, kommentarij_pust: true, fajly: Object.fromEntries(Object.entries(f).map(([n, b]) => [n, { bajt: b.length, sha256: sha(b) }])) }));
  const files = Object.fromEntries([...Object.entries(f), ["SOSTAV.json", sostav]].map(([n, b]) => [n, (b as Buffer).toString("base64")]));
  const z = await api.post(`${BASE}/api/trial/worker/rebuild/${lease.id}/zhurnal`, { headers: AUTH, data: { ...lease, files } });
  expect(z.status(), await z.text()).toBe(200);
  const pub = await api.post(`${BASE}/api/trial/worker/rebuild/publish`, { headers: AUTH, data: { ...lease, jobId: id, bundle, sha256: sha(bundle), plan, zametki: "e2e К12" } });
  expect(pub.status(), await pub.text()).toBe(200);
  return { nomer, version: ((await pub.json()) as { version: number }).version };
}

/** Разметка не меняется два кадра подряд (страница дорисовала). Ошибка «контекст уничтожен» — идёт перезагрузка, ждём дальше. */
async function quiet(f: Page | Frame) {
  await expect.poll(() => f.evaluate(() => new Promise<boolean>((res) => {
    let moved = false;
    const mo = new MutationObserver(() => { moved = true; });
    mo.observe(document.body, { subtree: true, childList: true, attributes: true, characterData: true });
    requestAnimationFrame(() => requestAnimationFrame(() => { mo.disconnect(); res(!moved); }));
  })).catch(() => false), { message: "страница не затихла (идёт перерисовка/перезагрузка)", timeout: 20_000 }).toBe(true);
}
/** Страница с ключом после загрузки сама дочитывает `edits` и `rebuild-status` и затем перерисовывает план (tcfInit): ответ `rebuild-status` — конец этой загрузки.
 *  Счётчик ответов: после перезагрузки страницы он растёт ещё раз. */
async function still(page: Page) {
  await expect.poll(() => page.evaluate(() => new Promise<boolean>((res) => {
    const t = () => { const r = (document.querySelector(".tr-op-wrap svg") as SVGSVGElement).getBoundingClientRect(); return [r.x, r.y, r.width, r.height, window.scrollY].join(); };
    const a = t(); requestAnimationFrame(() => requestAnimationFrame(() => res(a === t())));
  })), { message: "лист двигается", timeout: 20_000 }).toBe(true);
}
/** Страница тура в первые доли секунды сама переходит дальше (адрес с ключом) и обрывает первую навигацию: net::ERR_ABORTED — не сбой; готовность ждут следующие ожидания. */
async function gotoTour(page: Page, url: string) {
  try {
    await page.goto(url);
  } catch (e) {
    if (!/ERR_ABORTED|interrupted by another navigation/.test(String(e))) throw e;
  }
}
function initDone(page: Page) {
  let n = 0;
  page.on("response", (r) => { if (/\/rebuild-status\?/.test(r.url())) { void r.finished().then(() => { n++; }, () => {}); } });
  return {
    n: () => n,
    async wait(count: number, f: Page | Frame = page) {
      await expect.poll(() => n, { message: "страница не дочитала данные (rebuild-status)", timeout: 40_000 }).toBeGreaterThanOrEqual(count);
      await quiet(f);
    },
  };
}
async function openTour(page: Page, id: string, k: string, lang = "ru") {
  const bad: string[] = [];
  page.on("pageerror", (e) => bad.push(`pageerror: ${e.message}`));
  page.on("console", (m) => { if (m.type() === "error") bad.push(`console: ${m.text()}`); });
  page.on("response", (r) => { if (r.status() >= 400) bad.push(`${r.status()} ${r.url()}`); });
  const init = initDone(page);
  await gotoTour(page, `${BASE}/try/${id}/tour/?k=${k}&lang=${lang}&vkladka=plan&staryj=1#plan`);
  try {
    await expect(page.locator("#flatRooms .tr-op-wrap, #flatRooms svg").first()).toBeVisible({ timeout: 20_000 });
    await init.wait(1);
  } catch (e) {
    throw new Error(`${(e as Error).message}\nURL: ${page.url().replace(/k=[A-Za-z0-9_-]{22}/, "k=…")}\nbody: ${(await page.locator("body").innerText()).slice(0, 300)}\n${bad.join("\n")}`);
  }
}
const EDIT_OPEN = 'button[data-tr-op="open"]';
const NOTE = "[data-z44r-note]";
const VERS = `${NOTE}[data-z44r-note="vers"]`;
const NAME = "[data-z44r-vname]";
const ARR = (d: "prev" | "next") => `[data-z44r="${d}"]`;
const NEKORR = '[data-z44r="nekorr"]';
const MODAL = (m: "ask" | "thanks") => `[data-z44r-modal="${m}"]`;
const meterOf = (page: Page) => page.locator("[data-z44r-bmeter]");
async function toAuto(page: Page) {
  await page.locator(EDIT_OPEN).click();
  await page.locator('[data-z44-tab="a"]').click();
  await expect(page.locator('[data-z44r-root="draw"]')).toBeVisible();
}
async function drawFrame(page: Page, a: [number, number], b: [number, number]) {
  const box = await page.evaluate(() => {
    const svg = document.querySelector("svg[data-tr-op-svg]") as SVGSVGElement;
    window.scrollBy(0, svg.getBoundingClientRect().top - 90);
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
async function sendOne(page: Page) {
  await toAuto(page);
  await drawFrame(page, [0.25, 0.25], [0.55, 0.55]);
  // прежний готовый результат ещё не принят: страница сама шлёт «принять» и повторяет заявку — смотрим на заявку с рамками (первый ответ может быть 409 busy)
  const reply = page.waitForResponse(
    (r) => /\/api\/trial\/[^/]+\/dorabotka$/.test(r.url()) && r.request().method() === "POST" && (r.request().postData() ?? "").includes('"oblasti"') && r.status() < 300,
  );
  await page.locator('[data-z44r="send"]').click();
  const r = await reply;
  expect(r.status(), `${JSON.stringify(r.request().postDataJSON())} → ${await r.text()}`).toBe(202);
  await expect(page.locator(`${NOTE}[data-z44r-note="wait"]`)).toBeVisible();
}
async function snap(page: Page, name: string) {
  const dir = process.env.TRY_SNIMKI;
  if (!dir) return;
  await fs.mkdir(dir, { recursive: true });
  const keep = page.viewportSize()!;
  for (const v of VIEWS) {
    await page.setViewportSize({ width: v.width, height: v.height });
    await page.evaluate(() => {
      const n = document.querySelector("[data-z44r-note]") as HTMLElement | null;
      const h = (n || document.querySelector("[data-z44-host]")) as HTMLElement | null;
      if (h) window.scrollBy(0, h.getBoundingClientRect().top - 90); else window.scrollTo(0, 0);
    });
    await page.waitForTimeout(350);
    await page.screenshot({ path: path.join(dir, `${name}-${v.tag}.png`) });
  }
  await page.setViewportSize(keep);
}

/** Правка до конца: рамка → отправить → (ожидание на экране) → заглушка воркера публикует → страница сама берёт новую версию. */
async function oneEdit(page: Page, api: APIRequestContext, id: string, name: string, shot?: string) {
  await sendOne(page);
  if (shot) await snap(page, `${shot}-ozhidanie`);
  await workerOblast(api, id);
  await expect(page.locator(VERS).locator(NAME)).toContainText(name, { timeout: 40_000 });
}
const dorabotkaOf = async (api: APIRequestContext, id: string, k: string) =>
  ((await (await api.get(`${BASE}/api/trial/${id}/edits?k=${k}`)).json()) as { dorabotka: { ostalos: number; sostoyanie: string; nekorrektna: boolean;
    versii: { nomer: number; podpis: string; versiya_tura: number; tekushchaya: boolean }[] } }).dorabotka;
/** Листание версий: после каждой публикации страница сама перезагружается, и нажатие в этот момент пропадает. Нажимаем, только пока сервер не на нужной версии, и ждём её подпись; потеряно — нажмём снова. */
async function listat(page: Page, api: APIRequestContext, id: string, k: string, arrow: "prev" | "next", nomer: number, name: string) {
  await expect(async () => {
    const d = await dorabotkaOf(api, id, k);
    if (d.versii.find((v) => v.tekushchaya)?.nomer !== nomer) await page.locator(VERS).locator(ARR(arrow)).click({ timeout: 5_000 });
    await expect(page.locator(VERS).locator(NAME)).toContainText(name, { timeout: 8_000 });
  }).toPass({ timeout: 60_000 });
}
const bundleVersion = async (id: string) => Number((await pg`select bundle_version from trial_jobs where id = ${id}`)[0]!.bundle_version);

test("сквозной путь (RU): рамка → отправить → ожидание → готово → вторая правка → листание версий → «Планировка некорректна» → Да → Спасибо", async ({ page, request }) => {
  const { id, k } = await ready(page, request);
  await openTour(page, id, k);
  await expect(page.locator(VERS)).toHaveCount(0);                         // до правки блока версий нет
  await expect(page.locator(NEKORR)).toHaveCount(0);
  const v0 = await bundleVersion(id);
  await snap(page, "k12-do-pravki");

  await oneEdit(page, request, id, "1-я исправленная", "k12-1");
  expect((await dorabotkaOf(request, id, k)).ostalos).toBe(1);
  await expect(meterOf(page)).toContainText("1 из 2");
  await expect(page.locator(NEKORR)).toHaveCount(0);
  await snap(page, "k12-gotovo-1");
  await oneEdit(page, request, id, "2-я исправленная", "k12-2");
  const d2 = await dorabotkaOf(request, id, k);
  expect([d2.ostalos, d2.versii.length, d2.versii.filter((v) => v.tekushchaya).map((v) => v.nomer)]).toEqual([0, 3, [2]]);
  await expect(page.locator(NEKORR)).toBeVisible();
  await snap(page, "k12-gotovo-2");
  const vPub = await bundleVersion(id);
  expect(vPub).toBeGreaterThan(v0);

  // листание: «Исходная» ← «1-я» ← «2-я»; каждый шаг — настоящий vybrat: тур публикуется вперёд новым номером, «Осталось» не двигается
  await listat(page, request, id, k, "prev", 1, "1-я исправленная");
  await listat(page, request, id, k, "prev", 0, "Исходная");
  await snap(page, "k12-vers-iskhodnaya");
  const dI = await dorabotkaOf(request, id, k);
  expect([dI.ostalos, dI.versii.filter((v) => v.tekushchaya).map((v) => v.nomer)]).toEqual([0, [0]]);
  expect(await bundleVersion(id)).toBeGreaterThan(vPub);
  await expect(meterOf(page)).toContainText("0 из 2");
  await listat(page, request, id, k, "next", 1, "1-я исправленная");
  await listat(page, request, id, k, "next", 2, "2-я исправленная");
  await expect(page.locator(VERS).locator(ARR("next"))).toBeDisabled({ timeout: 40_000 });

  // «Планировка некорректна» → «Нет» (ничего не пишет) → «Да» → «Спасибо»; после перезагрузки кнопки нет
  await page.locator(NEKORR).click();
  const dlg = page.locator(MODAL("ask"));
  await expect(dlg).toContainText("Вы уверены, что ни один из вариантов планировки нельзя взять в работу?");
  await snap(page, "k12-nekorr-okno");
  await dlg.locator('[data-z44r="dno"]').click();
  await expect(dlg).toHaveCount(0);
  expect((await dorabotkaOf(request, id, k)).nekorrektna).toBe(false);
  await page.locator(NEKORR).click();
  await page.locator(MODAL("ask")).locator('[data-z44r="dyes"]').click();
  const thanks = page.locator(MODAL("thanks"));
  await expect(thanks).toContainText("Спасибо, информация будет разобрана нашими специалистами.");
  await snap(page, "k12-nekorr-spasibo");
  await thanks.locator('[data-z44r="dclose"]').click();
  await expect(page.locator(NEKORR)).toHaveCount(0);
  expect((await dorabotkaOf(request, id, k)).nekorrektna).toBe(true);
  expect(Number((await pg`select count(*)::int as n from trial_nekorrektnye where job_id = ${id}`)[0]!.n)).toBe(1);
  await page.reload();
  await expect(page.locator(VERS).locator(NAME)).toContainText("2-я исправленная", { timeout: 40_000 });
  await expect(page.locator(NEKORR)).toHaveCount(0);
});

test("сбой воркера (отказ «вне выделенного»): правка не потрачена, плашка «Не получилось…», рисовать можно снова", async ({ page, request }) => {
  const { id, k } = await ready(page, request);
  await openTour(page, id, k);
  await sendOne(page);
  await workerOblast(request, id, "otkaz_vne");
  const note = page.locator(`${NOTE}[data-z44r-note="sboj"]`);
  await expect(note).toContainText("Не получилось — правка не потрачена. Можно попробовать ещё раз", { timeout: 25_000 });
  await snap(page, "k12-sboj");
  const d = await dorabotkaOf(request, id, k);
  expect([d.ostalos, d.versii.length]).toEqual([2, 0]);
  await note.locator('button[data-z44r="hide"]').click();
  await page.locator(EDIT_OPEN).click();
  await page.locator('[data-z44-tab="a"]').click();
  await expect(page.locator('[data-z44r="draw"]')).toBeEnabled();
});

test("английский: плашка, листалка, красная кнопка и окна без кириллицы на настоящих ручках", async ({ page, request }) => {
  const { id, k } = await ready(page, request);
  await openTour(page, id, k, "en");
  const ru = /[А-Яа-яЁё]/;
  await sendOne(page);
  await expect(page.locator(NOTE).first()).not.toHaveText(ru);
  await workerOblast(request, id);
  await expect(page.locator(VERS).locator(NAME)).toContainText("1st correction", { timeout: 40_000 }).catch(async () => {
    throw new Error(`подпись версии: «${await page.locator(VERS).innerText()}»`);
  });
  await sendOne(page);
  await workerOblast(request, id);
  await expect(page.locator(VERS).locator(NAME)).toContainText("2nd correction", { timeout: 40_000 });
  await expect(page.locator(VERS)).not.toHaveText(ru);
  await snap(page, "k12-en-gotovo");
  await expect(page.locator(NEKORR)).toHaveText("Layout is incorrect");
  await page.locator(NEKORR).click();
  await expect(page.locator(MODAL("ask"))).not.toHaveText(ru);
  await snap(page, "k12-en-okno");
  await page.locator(MODAL("ask")).locator('[data-z44r="dyes"]').click();
  await expect(page.locator(MODAL("thanks"))).toBeVisible();
  await expect(page.locator(MODAL("thanks"))).not.toHaveText(ru);
  await snap(page, "k12-en-spasibo");
});

test("в оболочке сотни (<object>, staryj=1 и k): рамка → правка воркером → листание «Исходная», k доходит до настоящих ручек", async ({ page, request }) => {
  const { id, k } = await ready(page, request);
  await page.goto(`${BASE}/try`, { waitUntil: "networkidle" });
  const init = initDone(page);
  await page.evaluate((src) => {
    const o = document.createElement("object");
    o.type = "text/html"; o.data = src; o.id = "z44-obj"; o.style.cssText = "width:1100px;height:900px;border:0";
    document.body.replaceChildren(o);
  }, `/try/${id}/tour?lang=ru&k=${k}&vkladka=plan&staryj=1#plan`);
  const innerNow = () => page.frames().find((x) => /\/tour/.test(x.url()) && x !== page.mainFrame());
  const inner = async () => {
    await expect.poll(() => !!innerNow(), { message: "страница в <object> не открылась: " + page.frames().map((x) => x.url()).join(" | "), timeout: 60_000 }).toBe(true);
    return innerNow()!;
  };
  const f = await inner();
  await expect(f.locator(EDIT_OPEN)).toBeVisible({ timeout: 30_000 });
  await init.wait(1, f);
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
  expect((await dorabotkaOf(request, id, k)).sostoyanie).toBe("ochered");
  await workerOblast(request, id);
  // правка готова → страница сама перезагружается за новой версией (z44rReload): ждём второй конец загрузки (rebuild-status) и тишину, только потом листаем
  await init.wait(2, await inner());
  const g = await inner();
  await expect(g.locator(VERS)).toHaveCount(1);
  await expect(g.locator(VERS).locator(NAME)).toContainText("1-я исправленная");
  await g.locator(VERS).locator(ARR("prev")).click();
  await expect.poll(async () => (await (await inner()).locator(VERS).locator(NAME).textContent().catch(() => "")) ?? "", { timeout: 40_000 }).toContain("Исходная");
  const d = await dorabotkaOf(request, id, k);
  expect(d.versii.filter((v) => v.tekushchaya).map((v) => v.nomer)).toEqual([0]);
});

const S4 = { result: path.join(process.cwd(), "tests/fixtures/trial-k12-stena-result.json"), plan: path.join(process.cwd(), "tests/fixtures/trial-s4-plan.json") };
const gl = <T>(page: Page, code: string) => page.evaluate((c) => (0, eval)(c) as T, code);
/** Точка листа (см панели p0) → пиксели окна, как её рисует страница. */
const sheetPx = (page: Page, x: number, y: number) => page.evaluate(([cx, cy]) => {
  const svg = document.querySelector(".tr-op-wrap svg") as SVGSVGElement;
  const m = (0, eval)(`troToM(troTf("p0"), [${cx}, ${cy}])`) as number[];
  const pt = svg.createSVGPoint(); pt.x = m[0]!; pt.y = m[1]!;
  const q = pt.matrixTransform(svg.getScreenCTM()!);
  return { x: q.x, y: q.y };
}, [x, y] as [number, number]);
/** Точка куска стены на листе (см панели p0, y — линия стены, x0..x1 — её длина) с запасом ±4 px от зоны правки названия/площади: пальцем зона — вся подпись, нажатие в неё открывает «Название»; click приходит с целыми координатами, поэтому запас. Ближайшая к середине. */
const wallFreePx = (page: Page, y: number, x0: number, x1: number) => page.evaluate(([cy, a, b]) => {
  const svg = document.querySelector(".tr-op-wrap svg") as SVGSVGElement;
  const mid = (a! + b!) / 2, xs: number[] = [];
  for (let x = a! + 20; x <= b! - 20; x += 5) xs.push(x);
  xs.sort((p, q) => Math.abs(p - mid) - Math.abs(q - mid));
  for (const cx of xs) {
    const m = (0, eval)(`troToM(troTf("p0"), [${cx}, ${cy}])`) as number[];
    const pt = svg.createSVGPoint(); pt.x = m[0]!; pt.y = m[1]!;
    const q = pt.matrixTransform(svg.getScreenCTM()!);
    const busy = [-4, 0, 4].some((dx) => [-4, 0, 4].some((dy) => document.elementsFromPoint(Math.floor(q.x) + dx, Math.floor(q.y) + dy).some((n) => n.closest("[data-area],[data-area-name],[data-area-hit]"))));
    if (!busy) return { x: q.x, y: q.y };
  }
  return null;
}, [y, x0, x1] as [number, number, number]);
const wallState = (page: Page) => gl<{ piece: unknown; delta: number; err: string; snap: number | null; pos: number; axis: string } | null>(page,
  `TRO.wall&&{piece:TRO.wall.piece&&{axis:TRO.wall.piece.axis,pos:TRO.wall.piece.pos,lo:TRO.wall.piece.lo,hi:TRO.wall.piece.hi,ends:TRO.wall.piece.ends.map(e=>e.type)},delta:TRO.wall.delta,err:TRO.wall.err,snap:TRO.wall.snapTo?Math.round(TRO.wall.snapTo.dist):null,pos:TRO.wall.wall.pos,axis:TRO.wall.wall.axis}`);

// «Двигать стену» (К9б + n27): у куска с концом у стены тяга идёт к внешнему контуру. Тянем за конец куска y=100 (стена x=150, у неё снаружи «Балкон» только на части длины):
//   вправо — до стены x=500 ≤ 50 см → «Конец притянут к стене»; влево — «Балкон» (x=110) ближе 50 см, но внешний контур главнее: стена стоит на контуре, подсказка «Дальше — край квартиры»
const STENA_PROFILES = [
  { tag: "pk", viewport: { width: 1280, height: 800 }, touch: false },
  { tag: "tel", viewport: { width: 375, height: 667 }, touch: true },
];
for (const pr of STENA_PROFILES) {
  test(`К12 · стена у контура · ${pr.tag}: тяга конца куска — прилипание к стене, у внешнего контура контур главнее (RU)`, async ({ browser, request }) => {
    const ctx = await browser.newContext({ viewport: pr.viewport, hasTouch: pr.touch, isMobile: pr.touch, storageState: "e2e/cookies-seen.json" });
    const page = await ctx.newPage();
    const { id, k } = await ready(page, request, S4);
    const init = initDone(page);
    await gotoTour(page, `${BASE}/try/${id}/tour/?k=${k}&lang=ru&vkladka=plan&staryj=1#plan`);
    await expect(page.locator(EDIT_OPEN)).toBeVisible({ timeout: 30_000 });
    await init.wait(1);
    await page.locator(EDIT_OPEN).click();
    await page.locator('[data-z44-tab="m"]').click();
    await expect(page.locator(".tr-op-wrap svg")).toBeVisible();
    await quiet(page);
    await page.evaluate(() => { const r = (document.querySelector(".tr-op-wrap svg") as SVGSVGElement).getBoundingClientRect(); window.scrollBy(0, r.top - 90); });
    const info = page.locator("[data-tr-op-info]").first();
    const shot = async (name: string) => {
      const dir = process.env.TRY_SNIMKI;
      if (!dir) return;
      await fs.mkdir(dir, { recursive: true });
      await page.waitForTimeout(300);
      await page.screenshot({ path: path.join(dir, `k12-stena-${name}-${pr.tag}.png`) });
    };

    // кусок стены y=100 между x=150 и x=500: оба конца — углы
    await still(page);
    const sel = (await wallFreePx(page, 100, 150, 500))!;
    expect(sel, "на куске стены нет точки вне зоны правки названия").not.toBeNull();
    await page.mouse.click(sel.x, sel.y);
    const w0 = (await wallState(page))!;
    expect([w0.piece, w0.delta, w0.err]).toEqual([{ axis: "y", pos: 100, lo: 150, hi: 500, ends: ["corner", "corner"] }, 0, ""]);
    await shot("1-kusok");

    // тянем левый конец (x=150): стена x=150 идёт вправо; на x=450 до стены x=500 остаётся ровно 50 см → притянулась
    const start = await sheetPx(page, 150, 100);
    await page.mouse.move(start.x, start.y);
    await page.mouse.down();
    const right = await sheetPx(page, 450, 100);
    await page.mouse.move(right.x, right.y, { steps: 10 });
    const s1 = (await wallState(page))!;
    expect([s1.axis, s1.pos, s1.delta, s1.err, s1.snap]).toEqual(["x", 150, 350, "", 50]);
    await expect(info).toContainText("Конец притянут к стене (оставалось 50 см)");
    await shot("2-prilipla");

    // назад и влево: за линию 150 — наружу; «Балкон» (x=110) ближе 50 см, но стена упирается в контур и не уходит, прилипания нет
    const left = await sheetPx(page, 130, 100);
    await page.mouse.move(left.x, left.y, { steps: 14 });
    const s2 = (await wallState(page))!;
    expect([s2.delta, s2.err, s2.snap]).toEqual([0, "wall_outer", null]);
    await expect(info).toContainText("Дальше — край квартиры: стена упёрлась во внешний контур");
    await shot("3-kontur");

    // ещё дальше влево, к самому Балкону — то же самое, ни шагу за контур
    const far = await sheetPx(page, 100, 100);
    await page.mouse.move(far.x, far.y, { steps: 6 });
    const s3 = (await wallState(page))!;
    expect([s3.delta, s3.err, s3.snap]).toEqual([0, "wall_outer", null]);

    // и опять вправо, отпускаем у стены: сдвиг ложится на план (комнаты изменили охват), подсказка контура ушла
    await page.mouse.move(right.x, right.y, { steps: 14 });
    expect(((await wallState(page))!).snap).toBe(50);
    await page.mouse.up();
    expect(await page.evaluate(() => (0, eval)("!!(TRG.ov&&TRG.ov.rooms['p0-r0'])"))).toBe(true);
    const gostinaya = await page.evaluate(() => (0, eval)("TRG.ov.rooms['p0-r0'].bbox") as { x: number; w: number });
    expect([gostinaya.x, gostinaya.w]).toEqual([500, 50]);
    await shot("4-otpustili");
    await ctx.close();
  });
}

// Полоса правки (n28): «+ Стена» (рисование, data-tr-nw) и «Двигать стену» (data-tr-add="wall", troWallStart) рядом, обе видны, не наезжают; каждая делает своё
for (const pr of STENA_PROFILES) {
  test(`К12 · полоса правки · ${pr.tag}: «+ Стена» рисует, «Двигать стену» двигает, кнопки не наезжают (RU)`, async ({ browser, request }) => {
    const ctx = await browser.newContext({ viewport: pr.viewport, hasTouch: pr.touch, isMobile: pr.touch, storageState: "e2e/cookies-seen.json" });
    const page = await ctx.newPage();
    const { id, k } = await ready(page, request, S4);
    const init = initDone(page);
    await gotoTour(page, `${BASE}/try/${id}/tour/?k=${k}&lang=ru&vkladka=plan&staryj=1#plan`);
    await expect(page.locator(EDIT_OPEN)).toBeVisible({ timeout: 30_000 });
    await init.wait(1);
    await page.locator(EDIT_OPEN).click();
    await page.locator('[data-z44-tab="m"]').click();
    await expect(page.locator(".tr-op-wrap svg")).toBeVisible();
    await quiet(page);
    const nw = page.locator("[data-tr-nw]"), mv = page.locator('[data-tr-add="wall"]');
    await expect(async () => { await nw.scrollIntoViewIfNeeded({ timeout: 2000 }); }).toPass({ timeout: 15_000 });   // полоса перерисовывается — локатор берётся заново на каждой попытке
    await expect(nw).toBeVisible();
    await expect(mv).toBeVisible();
    await expect(nw).toContainText("+ Стена");
    await expect(mv).toContainText("Двигать стену");
    const boxes = await page.locator(".tr-ob .rw button").evaluateAll((bs) => bs.map((b) => { const r = b.getBoundingClientRect(); return { t: (b.textContent || "").trim(), l: r.left, r: r.right, tp: r.top, bt: r.bottom }; }));
    expect(boxes.length).toBeGreaterThan(3);
    for (let i = 0; i < boxes.length; i++) {
      expect(boxes[i]!.l, boxes[i]!.t).toBeGreaterThanOrEqual(0);
      expect(boxes[i]!.r, boxes[i]!.t).toBeLessThanOrEqual(pr.viewport.width);
      for (let j = i + 1; j < boxes.length; j++) {
        const a = boxes[i]!, b = boxes[j]!;
        const overlap = a.l < b.r - 0.5 && b.l < a.r - 0.5 && a.tp < b.bt - 0.5 && b.tp < a.bt - 0.5;
        expect(overlap, `${a.t} ∩ ${b.t}`).toBe(false);
      }
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    const shot = async (name: string) => {
      const dir = process.env.TRY_SNIMKI;
      if (!dir) return;
      await fs.mkdir(dir, { recursive: true });
      await page.waitForTimeout(300);
      await page.screenshot({ path: path.join(dir, `k12-polosa-${name}-${pr.tag}.png`) });
    };
    await shot("1-obe");

    // «Двигать стену»: нажали кнопку, щёлкнули по куску стены y=100, тянем точку посередине поперёк
    await mv.click();
    await expect(mv).toHaveAttribute("aria-pressed", "true");
    await page.evaluate(() => { const r = (document.querySelector(".tr-op-wrap svg") as SVGSVGElement).getBoundingClientRect(); window.scrollBy(0, r.top - 90); });
    const sel = (await wallFreePx(page, 100, 150, 500))!;
    expect(sel, "на куске стены нет точки вне зоны правки названия").not.toBeNull();
    await page.mouse.click(sel.x, sel.y);
    const w0 = (await wallState(page))!;
    expect([w0.axis, w0.pos, w0.delta]).toEqual(["y", 100, 0]);
    const wm = await gl<number[]>(page, "troWallMid(TRO.wall,0)");
    const mid = await sheetPx(page, wm[0]!, wm[1]!);
    await page.mouse.move(mid.x, mid.y);
    await page.mouse.down();
    // −25, не −50: линия на 10 см и ближе к соседней стене (y=60) прилипает к ней (Z63, wall_gap_cm=10); −50 даёт ровно −40
    const to = await sheetPx(page, wm[0]!, wm[1]! - 25);
    await page.mouse.move(to.x, to.y, { steps: 10 });
    expect(((await wallState(page))!).delta).toBe(-25);
    await expect(page.locator("[data-tr-op-info]").first()).toContainText("−25 см");
    await shot("2-dvigat");
    await page.mouse.up();

    // «+ Стена»: режим рисования, подсказка «Нажмите там, где начинается стена, и проведите линию…» (Z52 удлинил); «Двигать» выключен
    await expect(async () => { await nw.scrollIntoViewIfNeeded({ timeout: 2000 }); }).toPass({ timeout: 15_000 });   // полоса перерисовывается — локатор берётся заново на каждой попытке
    await nw.click();
    await expect(nw).toHaveAttribute("aria-pressed", "true");
    await expect(mv).toHaveAttribute("aria-pressed", "false");
    await page.evaluate(() => { const r = (document.querySelector(".tr-op-wrap svg") as SVGSVGElement).getBoundingClientRect(); window.scrollBy(0, r.top - 90); });
    await expect(page.locator("[data-tr-op-info]").first()).toContainText("Нажмите там, где начинается стена");
    const da = await sheetPx(page, 330, 160), db = await sheetPx(page, 330, 60);
    await page.mouse.move(da.x, da.y);
    await page.mouse.down();
    await page.mouse.move(db.x, db.y, { steps: 8 });
    expect(await gl<string>(page, "TRO.nw&&TRO.nw.axis")).toBe("y");
    await shot("3-risovat");
    await page.mouse.up();
    await ctx.close();
  });
}
