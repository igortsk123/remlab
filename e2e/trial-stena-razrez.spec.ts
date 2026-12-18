import { spawn, type ChildProcess } from "node:child_process";
import { promises as fs } from "node:fs";
import path from "node:path";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import postgres from "postgres";
import { TRIAL_DB, TRIAL_ETAZHI_OWN_KEY, TRIAL_TOKEN } from "./trial-env";

// Z44 К9: кнопка «Стена» на странице тура — человек проводит стену от стены до стены, комната делится на две; «Сохранить» отправляет `split`.
// Страница — НАСТОЯЩАЯ (`tools/scout/flat215-demo/index.html`) на своём сервере за TRIAL_DORABOTKA=1. Витрина — папка K9_DEMO_DIR (index.html + lib/ с scene.json
// и сборкой движка, как /srv/demo); без неё и без TEST_DATABASE_URL проверка пропускается. Кадры: K9_SNIMKI=<папка>. Нужна сборка (`pnpm build`).
test.skip(!TRIAL_DB || !process.env.K9_DEMO_DIR, "нужны TEST_DATABASE_URL и K9_DEMO_DIR");
test.describe.configure({ mode: "serial" });

const PORT = Number(process.env.K9_PORT) || 3011;
const BASE = `http://127.0.0.1:${PORT}`;
const OWN = TRIAL_ETAZHI_OWN_KEY;
const AUTH = { Authorization: `Bearer ${TRIAL_TOKEN}` };
const SNIMKI = process.env.K9_SNIMKI;
const SHEET = path.join(process.cwd(), "tests/fixtures/trial-ask-sheet.jpg");
const RESULT = path.join(process.cwd(), "tests/fixtures/trial-s4-result.json");
const PLAN = path.join(process.cwd(), "tests/fixtures/trial-s4-plan.json");
let pg: ReturnType<typeof postgres>;
let server: ChildProcess;

test.beforeAll(async ({ request }) => {
  test.setTimeout(180_000);
  pg = postgres(TRIAL_DB!, { max: 2, onnotice: () => undefined });
  await pg`update trial_jobs set status = 'cancelled', finished_at = now(), lease_until = null where status in ('queued', 'running')`;
  await pg`update trial_rebuilds set status = 'failed', error_code = 'internal', finished_at = now() where status in ('queued', 'running')`;
  const dir = process.env.K9_TRIAL_DIR || path.join(process.cwd(), ".data/trial-e2e-k9");
  server = spawn("node_modules/.bin/next", ["start", "-p", String(PORT)], {
    stdio: "ignore",
    env: { ...process.env, DATABASE_URL: TRIAL_DB!, TRIAL_WORKER_TOKEN: TRIAL_TOKEN, TRIAL_DIR: dir, DEMO_DIR: process.env.K9_DEMO_DIR!, TRIAL_DAILY_CAP: "1000",
      REMLAB_FAKE_AI: "1", TRIAL_READER: "etazhi", TRIAL_OWN_KEY: OWN, TRIAL_KOMNATY_SHOW: "1", TRIAL_DORABOTKA: "1" },
  });
  await expect.poll(async () => (await request.get(`${BASE}/try`).catch(() => null))?.status(), { timeout: 120_000 }).toBe(200);
});
test.afterAll(async () => { server?.kill(); await pg?.end(); });

const ip = () => `10.9.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}`;
const sha256 = async (s: string) => (await import("node:crypto")).createHash("sha256").update(s).digest("hex");
type Lease = { id: string; attempt: number; leaseToken: string };
type Room = { id: string; name: string; kind: string; contour: number[][]; bbox: unknown; areaM2?: number };
type Panel = { id: string; title?: string; sheet?: unknown; rooms: Room[]; openings: unknown[] };

/** Задание до готового плана — как воркер: загрузка → claim → сборка тура → результат → план Этажей. → id и ключ правки. */
async function zadanie(page: Page, request: APIRequestContext, lang: string): Promise<{ id: string; k: string }> {
  await page.setExtraHTTPHeaders({ "x-forwarded-for": ip() });
  await page.goto(`${BASE}/try?lang=${lang}&o=${OWN}`);
  await page.locator('input[type="file"]').setInputFiles({ name: "plan-K9.jpg", mimeType: "image/jpeg", buffer: await fs.readFile(SHEET) });
  await page.getByTestId("try-listing").evaluate((el, v) => { (el as HTMLInputElement).value = v; }, "без размеров");
  await page.locator("form").getByRole("button", { name: /Построить 3D|Build 3D/ }).click();
  await page.waitForURL(new RegExp(`/try/[A-Za-z0-9_-]{22}\\?k=`), { timeout: 15_000 });
  const u = new URL(page.url());
  const id = u.pathname.split("/").pop()!, k = u.searchParams.get("k")!;
  const c = await request.post(`${BASE}/api/trial/worker/claim`, { headers: AUTH, data: { workerId: "e2e-k9", version: "e2e" } });
  const job = ((await c.json()) as { job: { id: string; attempt: number; leaseToken: string } }).job;
  expect(job.id).toBe(id);
  const lease: Lease = { id, attempt: job.attempt, leaseToken: job.leaseToken };
  const res = JSON.parse(await fs.readFile(RESULT, "utf8")) as { panels: Panel[] } & Record<string, unknown>;
  const geo = { w: 400, d: 300, title: "Гостиная", openings: [], radiators: [] };
  const bundle = JSON.stringify({
    trial: { job_id: id, scale: "area", panels: res.panels.map((p) => ({ id: p.id, title: p.title ?? null, sheet: p.sheet ?? null, walls: [], openings: p.openings,
      rooms: p.rooms.map((r, j) => ({ id: `room-${j}`, src_id: r.id, name: r.name, kind: r.kind, contour: r.contour, bbox: r.bbox, areaM2: r.areaM2 ?? null })) })) },
    room: geo, rooms_geo: { living: geo },
    apartment_rooms: [{ id: "living", furniture_state: "awaiting_check", furniture_text: "Размер может быть неточным." }],
    variants: [{ id: "trial-living", room_id: "living", style: "scandi", items: [], pending: false, furniture_state: "awaiting_check" }],
    feeds: {}, rules: {}, quiz: { questions: [{ id: "style" }] },
  });
  expect((await request.post(`${BASE}/api/trial/worker/bundle`, { headers: AUTH, data: { ...lease, bundle, sha256: await sha256(bundle) } })).status()).toBe(200);
  const plan = JSON.parse(await fs.readFile(PLAN, "utf8")) as { levels: { rooms: { area: number }[] }[] };
  const total = Math.round(plan.levels[0]!.rooms.reduce((a, r) => a + r.area, 0) * 10) / 10;
  const etazhi = { reader: "etazhi", snapshot: { name: "20261128-0400", sha256: "cc572784ba580ec4c9a20e99148cf495d86f1b186b18126544f0f38843580ddc", date: "28.11.2026 04:00" },
    verdict: "ready", verdictText: "Все комнаты сошлись с листом", rules: [], scale: { status: "area", lin: 0.02 }, sheetSha: "0123456789abcdef", readAt: "2026-11-28T21:00:00Z" };
  const fin = await request.post(`${BASE}/api/trial/worker/result`, { headers: AUTH,
    data: { ...lease, result: { ...res, scale: { ...(res.scale as object), status: "area", areaM2: total, areaSrc: "both" }, etazhi }, spentUsd: 0.1 } });
  expect(fin.status(), await fin.text()).toBe(200);
  expect((await request.post(`${BASE}/api/trial/worker/${id}/plan`, { headers: AUTH, data: { id, plan } })).status()).toBe(200);
  return { id, k };
}

async function kadr(page: Page, name: string) {
  if (!SNIMKI) return;
  await fs.mkdir(SNIMKI, { recursive: true });
  await page.waitForTimeout(300);
  await page.screenshot({ path: path.join(SNIMKI, `${name}.png`) });
}

/** Точка плана (см комнаты панели p0) → пиксели окна: так же, как её рисует страница. */
const nazhat = (page: Page, x: number, y: number) => page.evaluate(([cx, cy]) => {
  const svg = document.querySelector(".tr-op-wrap svg") as SVGSVGElement, tf = troTf("p0"), m = troToM(tf, [cx, cy]);
  const pt = svg.createSVGPoint(); pt.x = m[0]; pt.y = m[1];
  const q = pt.matrixTransform(svg.getScreenCTM()!);
  return { x: q.x, y: q.y };
}, [x, y] as [number, number]);

declare function troTf(panel: string): unknown;
declare function troToM(tf: unknown, p: number[]): [number, number];
declare const TRO: { nw: unknown; nwMode: boolean };
declare const TRG: { cuts: unknown[] };

const PROFILES = [
  { tag: "pk", lang: "ru", viewport: { width: 1280, height: 800 }, touch: false },
  { tag: "tel", lang: "ru", viewport: { width: 375, height: 667 }, touch: true },
  { tag: "pk-en", lang: "en", viewport: { width: 1280, height: 800 }, touch: false },
  { tag: "tel-en", lang: "en", viewport: { width: 375, height: 667 }, touch: true },
];

for (const pr of PROFILES) {
  test(`К9 · «Стена» · ${pr.tag}: нажал → ведёт → отпустил → разрез → «Удалить» → ↶ ↷ → «Сохранить» отправляет split`, async ({ browser, request }) => {
    test.setTimeout(180_000);
    const ru = pr.lang === "ru";
    const ctx = await browser.newContext({ viewport: pr.viewport, hasTouch: pr.touch, isMobile: pr.touch, storageState: "e2e/cookies-seen.json" });
    const page = await ctx.newPage();
    const { id, k } = await zadanie(page, request, pr.lang);
    await page.goto(`${BASE}/try/${id}/tour?k=${k}&lang=${pr.lang}&vkladka=plan&staryj=1#plan`);
    await page.getByRole("button", { name: ru ? /Редактировать/ : /Edit/ }).click({ timeout: 20_000 });
    await expect(page.locator("[data-z44-tab]").first()).toBeVisible({ timeout: 30_000 });
    await expect(async () => { await page.locator("[data-tr-nw]").scrollIntoViewIfNeeded({ timeout: 2000 }); }).toPass({ timeout: 15_000 });   // полоса перерисовывается — локатор берётся заново
    const stena = page.locator("[data-tr-nw]");
    await expect(stena).toBeVisible();
    await stena.click();
    await expect(stena).toHaveAttribute("aria-pressed", "true");
    await expect(page.locator(".tr-ob .st").first()).toContainText(ru ? "Нажмите там, где начинается стена" : "Tap where the wall starts");
    await kadr(page, `st1-${pr.tag}`);

    // висящая стена в гостиной: отпустили вдали от стен → «висит», сохранить закрыто, «Удалить» снимает
    await page.evaluate(() => { const r = (document.querySelector(".tr-op-wrap svg") as SVGSVGElement).getBoundingClientRect(); window.scrollBy(0, r.top - 90); });
    const a = await nazhat(page, 700, 357), b = await nazhat(page, 700, 157);
    await page.mouse.move(a.x, a.y); await page.mouse.down(); await page.mouse.move(b.x, b.y, { steps: 8 }); await page.mouse.up();
    await expect(page.locator('[data-tr-op="save"]')).toBeDisabled();
    await expect(page.locator(".tr-ob .st").first()).toContainText(ru ? "где отпустили" : "where you let go");
    await kadr(page, `st5-${pr.tag}`);
    await page.locator('[data-tr-op="del"]').click();
    await page.locator('[data-tr-op="delyes"]').click();
    expect(await page.evaluate(() => TRO.nw)).toBeNull();
    expect(await page.evaluate(() => TRG.cuts.length)).toBe(0);

    // кухня 497×267: стена по x=120 сверху вниз; ведут — «до стены N см», рядом со стеной — «притянется», отпустили — дотянулась
    const s0 = await nazhat(page, 120, 267), far = await nazhat(page, 120, 90), near = await nazhat(page, 120, 25), end = await nazhat(page, 120, 8);
    await page.mouse.move(s0.x, s0.y); await page.mouse.down(); await page.mouse.move(far.x, far.y, { steps: 8 });
    await kadr(page, `st4-${pr.tag}`);
    await page.mouse.move(near.x, near.y, { steps: 6 });
    await kadr(page, `st2-${pr.tag}`);
    await page.mouse.move(end.x, end.y, { steps: 3 }); await page.mouse.up();
    await expect(page.locator(".tr-ob .st").first()).toContainText(ru ? "Дотянулась" : "reached the other wall");
    expect(await page.evaluate(() => TRG.cuts.length)).toBe(1);
    await kadr(page, `st3-${pr.tag}`);
    await expect(page.locator('[data-tr-op="save"]')).toBeEnabled();

    // ↶ снимает разрез (комната снова целая), ↷ возвращает
    await page.locator('[data-tr-op="undo"]').click();
    expect(await page.evaluate(() => TRG.cuts.length)).toBe(0);
    await page.locator('[data-tr-op="redo"]').click();
    expect(await page.evaluate(() => TRG.cuts.length)).toBe(1);

    // «Сохранить» → один запрос room-edit с split (линия в исходных координатах, имена), черновик
    const reqP = page.waitForRequest((r) => r.method() === "POST" && r.url().includes("/room-edit"));
    const resP = page.waitForResponse((r) => r.request().method() === "POST" && r.url().includes("/room-edit"));
    await page.locator('[data-tr-op="save"]').click();
    const body = (await reqP).postDataJSON() as { draft: boolean; room: string; split: { line: number[][]; names: string[] } };
    expect(body.draft).toBe(true);
    expect(body.split.line).toHaveLength(2);
    expect(body.split.line[0]).toHaveLength(2);
    expect(body.split.names).toHaveLength(2);
    const res = await resP;
    expect(res.status(), await res.text()).toBe(200);
    expect(((await res.json()) as { ok: boolean }).ok).toBe(true);
    await expect(page.locator('[data-tr-op="save"]')).toHaveCount(0);   // режим правки закрыт
    expect(await page.evaluate(() => TRG.cuts.length)).toBe(0);
    await expect(page.getByText(ru ? "Сохранено" : "Saved").first()).toBeVisible();
    await expect(page.locator("svg text", { hasText: ru ? "Комната" : "Room" }).first()).toBeAttached();   // часть Б — отдельная комната на плане
    await kadr(page, `st6-${pr.tag}`);

    // «Подтвердить планировку» → пересборка; воркер при claim получает правки: родитель и часть Б (с разрезом)
    const conf = page.waitForResponse((r) => r.request().method() === "POST" && r.url().includes("/confirm"));
    await page.getByRole("button", { name: ru ? /Подтвердить планировку/ : /Confirm (the )?layout/i }).first().click();
    if (await page.locator('[data-tcf-dlg-act="go"]').count()) await page.locator('[data-tcf-dlg-act="go"]').click();
    expect([200, 202]).toContain((await conf).status());
    const c2 = await request.post(`${BASE}/api/trial/worker/claim`, { headers: AUTH, data: { workerId: "e2e-k9", version: "e2e", rebuilds: true, edit: true } });
    const claimed = (await c2.json()) as { rebuild: { id: string; edits?: { srcId: string; name: string; built: boolean; split?: { of: string; line: number[][] } }[] } | null };
    expect(claimed.rebuild).not.toBeNull();
    const parts = (claimed.rebuild!.edits ?? []).filter((e) => e.split);
    expect(parts).toHaveLength(1);
    expect(parts[0]!.split!.line).toHaveLength(2);
    expect(parts[0]!.built).toBe(false);
    await ctx.close();
  });
}
