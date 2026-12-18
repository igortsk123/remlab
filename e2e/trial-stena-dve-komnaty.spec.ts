import { promises as fs } from "node:fs";
import { createHash } from "node:crypto";
import path from "node:path";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import postgres from "postgres";
import { TRIAL_DB, TRIAL_DORABOTKA_BASE, TRIAL_DORABOTKA_DEMO, TRIAL_ETAZHI_OWN_KEY, TRIAL_TOKEN } from "./trial-env";

// Z52 · «+ Стена»: новая стена от стены до стены делит комнату на две (владелец TG 6856/6862/6965/6966). Страница — НАСТОЯЩАЯ (tools/scout/flat215-demo/index.html), лист — живой
// сотни v17: Спальня (p0-r4, 311,5 × 735 см). Стена от левой стены на уровне y=250 к правой (x=993): конец за контуром дальше 50 см — «висит», сохранить закрыт, контур цел;
// конец у стены — притягивается, комнат становится две, у каждой своя площадь (сумма = площади Спальни), «Сохранить» шлёт один room-edit с split (линия + два имени),
// после перезагрузки две комнаты на месте (черновик с сервера), EN. Кадры «до | после» 1280×800 и 375×667 — при заданной TRY_SNIMKI. Без TEST_DATABASE_URL — пропуск.
test.skip(!TRIAL_DB, "нужна TEST_DATABASE_URL");
test.describe.configure({ mode: "serial", timeout: 120_000 });

const BASE = TRIAL_DORABOTKA_BASE;
const OWN = TRIAL_ETAZHI_OWN_KEY;
const ZHIVOJ = { result: path.join(process.cwd(), "tests/fixtures/trial-kosaya-stena-zhivoj-result.json"), plan: path.join(process.cwd(), "tests/fixtures/trial-s4-plan.json") };
const SHEET = path.join(process.cwd(), "tests/fixtures/trial-ask-sheet.jpg");
const AUTH = { Authorization: `Bearer ${TRIAL_TOKEN}` };
const VIEWS = [{ tag: "pk", viewport: { width: 1280, height: 800 }, touch: false }, { tag: "tel", viewport: { width: 375, height: 667 }, touch: true }];
let pg: ReturnType<typeof postgres>;

test.beforeAll(async () => {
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
  await pg`update trial_rebuilds set status = 'failed', error_code = 'cancelled', finished_at = now(), lease_until = null where status in ('queued', 'running')`;
});
test.afterAll(async () => { await pg?.end(); });

const ip = () => `10.14.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}`;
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
  const r = await api.post(`${BASE}/api/trial/worker/claim`, { headers: AUTH, data: { workerId: "e2e-z63", version: "e2e" } });
  expect(r.status()).toBe(200);
  const { job } = (await r.json()) as { job: { id: string; attempt: number; leaseToken: string } | null };
  expect(job?.id).toBe(id);
  return { id, attempt: job!.attempt, leaseToken: job!.leaseToken };
}

async function ready(page: Page, request: APIRequestContext, srcIds = false): Promise<{ id: string; k: string }> {
  const { id, k } = await upload(page);
  const lease = await claimJob(request, id);
  const geo = { w: 400, d: 300, title: "Гостиная", openings: [], radiators: [] };
  const panels = (JSON.parse(await fs.readFile(ZHIVOJ.result, "utf8")) as { panels: { rooms: Record<string, unknown>[] }[] }).panels;
  if (srcIds) for (const p of panels) p.rooms.forEach((r, i) => { r.src_id = i; });   // как в боевом листе: сервер по src_id находит комнату правки (room-edit)
  const bundle = JSON.stringify({ trial: { job_id: id, scale: "not_verified", panels }, room: geo, rooms_geo: { living: geo },
    apartment_rooms: [{ id: "living", furniture_state: "awaiting_check", furniture_text: "Size may be approximate." }],
    variants: [{ id: "trial-living", room_id: "living", style: "scandi", items: [], pending: false, furniture_state: "awaiting_check" }],
    feeds: {}, rules: {}, quiz: { questions: [{ id: "style" }] } });
  const pub = await request.post(`${BASE}/api/trial/worker/bundle`, { headers: AUTH, data: { ...lease, bundle, sha256: sha(bundle) } });
  expect(pub.status(), await pub.text()).toBe(200);
  const plan = JSON.parse(await fs.readFile(ZHIVOJ.plan, "utf8")) as unknown;
  const p = await request.post(`${BASE}/api/trial/worker/${id}/plan`, { headers: AUTH, data: { id, plan } });
  expect(p.status(), await p.text()).toBe(200);
  const base = JSON.parse(await fs.readFile(ZHIVOJ.result, "utf8")) as Record<string, unknown>;
  const etazhi = { reader: "etazhi", snapshot: { name: "20261217-0400", sha256: "cc572784ba580ec4c9a20e99148cf495d86f1b186b18126544f0f38843580ddc", date: "17.12.2026 04:00" }, verdict: "ready", verdictText: "Все комнаты сошлись с листом", rules: [], scale: { status: "area", lin: 0.02 }, sheetSha: "0123456789abcdef", readAt: "2026-12-17T04:00:00Z" };
  const result = { ...base, scale: { ...(base.scale as object), status: "area", lin: 0.02 }, etazhi };
  const r = await request.post(`${BASE}/api/trial/worker/result`, { headers: AUTH, data: { ...lease, result, spentUsd: 0.1 } });
  expect(r.status(), await r.text()).toBe(200);
  return { id, k };
}

const EDIT_OPEN = 'button[data-tr-op="open"]';
const gl = <T>(page: Page, code: string) => page.evaluate((c) => (0, eval)(c) as T, code);
const sheetPx = (page: Page, x: number, y: number) => page.evaluate(([cx, cy]) => {
  const svg = document.querySelector(".tr-op-wrap svg") as SVGSVGElement;
  const m = (0, eval)(`troToM(troTf("p0"), [${cx}, ${cy}])`) as number[];
  const pt = svg.createSVGPoint(); pt.x = m[0]!; pt.y = m[1]!;
  const q = pt.matrixTransform(svg.getScreenCTM()!);
  return { x: q.x, y: q.y };
}, [x, y] as [number, number]);

// Спальня p0-r4: прямоугольник x 681,5–993, y 72–807 (311,5 × 735 см). Новая стена — по y=250 (выше подписи комнаты: на телефоне нажатие по подписи — правка площади), от левой стены к правой.
const ROOM = "p0-r4", X0 = 681.5, X1 = 993, Y = 250;
const LANGS = [{ lang: "ru", T: { start: "Нажмите там, где начинается стена", end: "Щёлкните там, где стена кончается", reached: "Дотянулась", saved: "Сохранено", kid: "Комната" } },
  { lang: "en", T: { start: "Tap where the wall starts", end: "Tap where the wall ends", reached: "reached the other wall", saved: "Saved", kid: "Room" } }];

for (const pr of VIEWS) for (const L of LANGS) {
  test(`«+ Стена» · ${pr.tag} · ${L.lang}: за контур не выходит → две комнаты с площадями → «Сохранить» → после перезагрузки так же`, async ({ browser, request }) => {
    const ctx = await browser.newContext({ viewport: pr.viewport, hasTouch: pr.touch, isMobile: pr.touch, storageState: "e2e/cookies-seen.json" });
    const page = await ctx.newPage();
    const { id, k } = await ready(page, request, true);
    const url = `${BASE}/try/${id}/tour?k=${k}&lang=${L.lang}&vkladka=plan&staryj=1#plan`;
    const open = async () => { await page.locator(EDIT_OPEN).click({ timeout: 30_000 }); await page.locator('[data-z44-tab="m"]').click();
      // в боевом туре названия даёт сборка (apartment_rooms); в усечённой фикстуре их нет, а сервер требует name — задаём как в бою
      await gl<number>(page, `[["p0-r0","Прихожая","Hall"],["p0-r1","Туалет","WC"],["p0-r2","Кухня","Kitchen"],["p0-r3","Гостиная","Living room"],["${ROOM}","Спальня","Bedroom"],["p0-r5","Ванная","Bathroom"],["p0-r6","Гардеробная","Dressing room"]].forEach(([i,r,e])=>D.apartment_rooms.push({id:i,titleRu:r,titleEn:e}))`);
    };
    const dir = process.env.TRY_SNIMKI;
    const view = async () => { const q = await sheetPx(page, (X0 + X1) / 2, 440); await page.evaluate((y) => window.scrollBy(0, y - window.innerHeight / 2), q.y); await page.waitForTimeout(250); };
    const shot = async (name: string) => { if (!dir) return; await fs.mkdir(dir, { recursive: true }); await view(); await page.waitForTimeout(300); await page.screenshot({ path: path.join(dir, `stena-${name}-${pr.tag}-${L.lang}.png`) }); };
    const state = () => gl<{ cuts: number; err: string; nw: boolean; ok: boolean }>(page, "({cuts:TRG.cuts.length,err:TRO.err||'',nw:!!TRO.nw,ok:!!(TRO.nw&&TRO.nw.ok)})");
    const areas = () => gl<Record<string, number>>(page, "(function(){const o={};for(const r of Object.keys(TCF_AREA||{}))o[r]=TCF_AREA[r];return o;})()");
    const hint = page.locator(".tr-ob .st").first();
    const draw = async (x1: number) => {
      const a = await sheetPx(page, X0, Y), b = await sheetPx(page, x1, Y);
      await page.mouse.move(a.x, a.y); await page.mouse.down(); await page.mouse.move(b.x, b.y, { steps: 8 }); await page.mouse.up();
    };

    await page.goto(url); await open();
    await expect(async () => { await page.locator("[data-tr-nw]").scrollIntoViewIfNeeded({ timeout: 2000 }); }).toPass({ timeout: 15_000 });   // полоса перерисовывается — локатор берётся заново
    await view();
    const before = await areas(), label = await gl<number>(page, `areaPanelRooms().find(r=>r.id==="${ROOM}").areaM2`);
    await shot("1-do");
    await page.locator("[data-tr-nw]").click();
    await expect(page.locator("[data-tr-nw]")).toHaveAttribute("aria-pressed", "true");
    await expect(hint).toContainText(L.T.start);
    await view();

    // конец дальше 50 см за правой стеной — стена не выходит за контур: «висит», комнат по-прежнему одна, «Сохранить» закрыт
    await draw(X1 + 60);
    expect(await state()).toMatchObject({ cuts: 0, nw: true, ok: false });
    expect((await state()).err, "причина названа").not.toBe("");
    await expect(page.locator('[data-tr-op="save"]')).toBeDisabled();
    expect(await areas(), "площади не изменились").toEqual(before);
    await shot("2-za-konturom");
    await page.locator('[data-tr-op="del"]').click();
    await page.locator('[data-tr-op="delyes"]').click();
    expect(await state()).toMatchObject({ cuts: 0, nw: false });

    // конец в 8 см от правой стены — притянулся, комната разрезана
    await view(); await draw(X1 - 8);
    await expect(hint).toContainText(L.T.reached);
    expect(await state()).toMatchObject({ cuts: 1, ok: true });
    const cut = await gl<{ id: string; of: string; d: number }>(page, "(function(){const c=TRG.cuts[0];return {id:c.id,of:c.of,d:c.d};})()");
    expect(cut).toMatchObject({ of: ROOM, d: X1 - X0 });
    const two = await areas();
    expect(Object.keys(two).sort(), "две комнаты — родитель и часть Б").toEqual([cut.id, ROOM].sort());
    // разрез делит подпись комнаты (она меньше контура: стены не в счёте) по площадям контуров частей; сумма = подпись до разреза
    expect(two[ROOM]! + two[cut.id]!, "сумма площадей = подпись Спальни до разреза").toBeCloseTo(label, 1);
    expect(two[ROOM], "родитель (большая часть, y 250–807)").toBeCloseTo(label * (807 - Y) / 735, 1);
    expect(two[cut.id], "часть Б (меньшая, y 72–250)").toBeCloseTo(label * (Y - 72) / 735, 1);
    await expect(page.locator('[data-tr-op="save"]')).toBeEnabled();
    const texts = await page.locator(".tr-op-wrap svg text").allTextContents();
    const dec = (v: number) => v.toFixed(2).replace(".", L.lang === "ru" ? "," : "."), joined = texts.join(" ");
    expect(joined, "подпись площади родителя на экране").toContain(dec(two[ROOM]!));
    expect(joined, "подпись площади части Б на экране").toContain(dec(two[cut.id]!));
    expect(joined, "часть Б названа").toContain(L.T.kid);
    await shot("3-posle");

    // «Сохранить» → один room-edit: линия по исходным координатам + два имени; дальше сервер держит черновик
    const posts: { draft: boolean; room: string; split?: { line: number[][]; names: string[] } }[] = [];
    page.on("request", (r) => { if (r.method() === "POST" && r.url().includes("/room-edit")) posts.push(r.postDataJSON() as (typeof posts)[number]); });
    const resP = page.waitForResponse((r) => r.request().method() === "POST" && r.url().includes("/room-edit"));
    await page.locator('[data-tr-op="save"]').click();
    const res = await resP;
    expect(res.status(), await res.text()).toBe(200);
    await page.waitForTimeout(1200);
    expect(posts, "один запрос на разрез").toHaveLength(1);
    expect(posts[0]!.draft).toBe(true);
    expect(posts[0]!.split!.line).toEqual([[X0, Y], [X1, Y]]);
    expect(posts[0]!.split!.names).toHaveLength(2);
    await expect(page.getByText(L.T.saved).first()).toBeVisible();

    // перезагрузка: сервер отдаёт черновик — те же две комнаты с теми же площадями
    await page.goto(url); await page.reload(); await open();
    await expect.poll(() => gl<number>(page, "(TCF.splits||[]).length"), { timeout: 20_000 }).toBe(1);
    const back = await areas();
    expect(Object.keys(back).sort(), "после перезагрузки комнат две").toHaveLength(2);
    expect(back[ROOM]).toBeCloseTo(two[ROOM]!, 1);
    expect(back[cut.id]).toBeCloseTo(two[cut.id]!, 1);
    expect(Object.values(back).reduce((a, b) => a + b, 0)).toBeCloseTo(label, 1);
    expect(await gl<string>(page, "TCF.splits[0].of")).toBe(ROOM);
    await shot("4-posle-perezagruzki");
    await ctx.close();
  });
}

// Второй жест — «щелчок: начало, щелчок: конец» (владелец TG 6965/6966): тот же разрез, то же притяжение к стене и «висит» за контуром; плашка длины не закрывает площадь меньшей части.
for (const pr of VIEWS) for (const L of LANGS) {
  test(`«+ Стена» двумя щелчками · ${pr.tag} · ${L.lang}: начало → конец у стены → две комнаты; за контуром «висит»; плашка длины отдельно от площади части Б`, async ({ browser, request }) => {
    const ctx = await browser.newContext({ viewport: pr.viewport, hasTouch: pr.touch, isMobile: pr.touch, storageState: "e2e/cookies-seen.json" });
    const page = await ctx.newPage();
    const { id, k } = await ready(page, request, true);
    const url = `${BASE}/try/${id}/tour?k=${k}&lang=${L.lang}&vkladka=plan&staryj=1#plan`;
    await page.goto(url);
    await page.locator(EDIT_OPEN).click({ timeout: 30_000 }); await page.locator('[data-z44-tab="m"]').click();
    await gl<number>(page, `[["p0-r0","Прихожая","Hall"],["p0-r1","Туалет","WC"],["p0-r2","Кухня","Kitchen"],["p0-r3","Гостиная","Living room"],["${ROOM}","Спальня","Bedroom"],["p0-r5","Ванная","Bathroom"],["p0-r6","Гардеробная","Dressing room"]].forEach(([i,r,e])=>D.apartment_rooms.push({id:i,titleRu:r,titleEn:e}))`);
    const dir = process.env.TRY_SNIMKI;
    const view = async () => { const q = await sheetPx(page, (X0 + X1) / 2, 440); await page.evaluate((y) => window.scrollBy(0, y - window.innerHeight / 2), q.y); await page.waitForTimeout(250); };
    const shot = async (name: string) => { if (!dir) return; await fs.mkdir(dir, { recursive: true }); await view(); await page.waitForTimeout(300); await page.screenshot({ path: path.join(dir, `stena2-${name}-${pr.tag}-${L.lang}.png`) }); };
    const state = () => gl<{ cuts: number; err: string; nw: boolean; ok: boolean; wait: boolean; d: number }>(page, "({cuts:TRG.cuts.length,err:TRO.err||'',nw:!!TRO.nw,ok:!!(TRO.nw&&TRO.nw.ok),wait:!!(TRO.nw&&TRO.nw.wait),d:TRO.nw?TRO.nw.d:0})");
    const areas = () => gl<Record<string, number>>(page, "(function(){const o={};for(const r of Object.keys(TCF_AREA||{}))o[r]=TCF_AREA[r];return o;})()");
    const hint = page.locator(".tr-ob .st").first();
    const tap = async (x: number, y: number) => {
      await view(); const q = await sheetPx(page, x, y);
      if (pr.touch) await page.touchscreen.tap(q.x, q.y); else await page.mouse.click(q.x, q.y);
      await page.waitForTimeout(150);
    };

    await view();
    const before = await areas(), label = await gl<number>(page, `areaPanelRooms().find(r=>r.id==="${ROOM}").areaM2`);
    await page.locator("[data-tr-nw]").click();
    await expect(hint).toContainText(L.T.start);

    // щелчок 1 — начало: линии ещё нет, подсказка зовёт ко второму щелчку, ничего не разрезано
    await tap(X0, Y);
    expect(await state()).toMatchObject({ cuts: 0, nw: true, wait: true, d: 0 });
    await expect(hint).toContainText(L.T.end);
    await expect(page.locator("[data-tr-nw-wait]")).toHaveCount(1);
    await shot("1-nachalo");

    // щелчок 2 дальше 50 см за правой стеной — «висит», сохранить закрыт, контур цел
    await tap(X1 + 60, Y);
    expect(await state()).toMatchObject({ cuts: 0, nw: true, wait: false, ok: false });
    expect((await state()).err, "причина названа").not.toBe("");
    await expect(page.locator('[data-tr-op="save"]')).toBeDisabled();
    expect(await areas(), "площади не изменились").toEqual(before);
    await shot("2-za-konturom");
    await page.locator('[data-tr-op="del"]').click();
    await page.locator('[data-tr-op="delyes"]').click();
    expect(await state()).toMatchObject({ cuts: 0, nw: false });

    // начало и конец в 8 см от правой стены — притянулся, комната разрезана
    await tap(X0, Y);
    if (!pr.touch) {   // мышь: после первого щелчка линия идёт за указателем
      await page.mouse.move((await sheetPx(page, X1 - 100, Y)).x, (await sheetPx(page, X1 - 100, Y)).y, { steps: 5 });
      await expect.poll(async () => (await state()).d, { timeout: 5000 }).toBeGreaterThan(100);
    }
    await tap(X1 - 8, Y);
    await expect(hint).toContainText(L.T.reached);
    expect(await state()).toMatchObject({ cuts: 1, ok: true, wait: false });
    const cut = await gl<{ id: string; of: string; d: number }>(page, "(function(){const c=TRG.cuts[0];return {id:c.id,of:c.of,d:c.d};})()");
    expect(cut).toMatchObject({ of: ROOM, d: X1 - X0 });
    const two = await areas();
    expect(two[ROOM]! + two[cut.id]!, "сумма площадей = подпись Спальни до разреза").toBeCloseTo(label, 1);
    expect(two[cut.id], "часть Б (меньшая, y 72–250): доля подписи по контуру").toBeCloseTo(label * (Y - 72) / 735, 1);
    await expect(page.locator('[data-tr-op="save"]')).toBeEnabled();

    // плашка длины не налезает на площадь меньшей части и не выходит за лист
    const dec = (v: number) => v.toFixed(2).replace(".", L.lang === "ru" ? "," : ".");
    const boxes = await page.evaluate((needle) => {
      const svg = document.querySelector(".tr-op-wrap svg")!;
      const pill = svg.querySelector('[data-tr-nw-pill="len"]')!.getBoundingClientRect();
      const lab = [...svg.querySelectorAll("text")].find((t) => (t.textContent || "").includes(needle))!.getBoundingClientRect();
      const s = svg.getBoundingClientRect();
      return { pill: [pill.left, pill.top, pill.right, pill.bottom], lab: [lab.left, lab.top, lab.right, lab.bottom], svg: [s.left, s.top, s.right, s.bottom] };
    }, dec(two[cut.id]!));
    const hit = !(boxes.pill[2]! <= boxes.lab[0]! || boxes.lab[2]! <= boxes.pill[0]! || boxes.pill[3]! <= boxes.lab[1]! || boxes.lab[3]! <= boxes.pill[1]!);
    expect(hit, `плашка длины ${JSON.stringify(boxes.pill)} и площадь части Б ${JSON.stringify(boxes.lab)} не пересекаются`).toBe(false);
    expect(boxes.pill[0]!).toBeGreaterThanOrEqual(boxes.svg[0]! - 1);
    expect(boxes.pill[2]!).toBeLessThanOrEqual(boxes.svg[2]! + 1);
    await shot("3-posle");

    // «Сохранить» — тот же один room-edit с линией по исходным координатам
    const resP = page.waitForResponse((r) => r.request().method() === "POST" && r.url().includes("/room-edit"));
    const body = page.waitForRequest((r) => r.method() === "POST" && r.url().includes("/room-edit"));
    await page.locator('[data-tr-op="save"]').click();
    expect((await resP).status()).toBe(200);
    expect((await body).postDataJSON().split.line).toEqual([[X0, Y], [X1, Y]]);
    await ctx.close();
  });
}
