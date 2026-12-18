import { promises as fs } from "node:fs";
import { createHash } from "node:crypto";
import path from "node:path";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import postgres from "postgres";
import { TRIAL_DB, TRIAL_DORABOTKA_BASE, TRIAL_DORABOTKA_DEMO, TRIAL_ETAZHI_OWN_KEY, TRIAL_TOKEN } from "./trial-env";

// Z63 · прилипание стены к линии соседней (владелец TG 7124: «чтоб эффект прилипания был»). Страница — НАСТОЯЩАЯ (tools/scout/flat215-demo/index.html), лист — живой
// сотни v17 (Прихожая/Гардеробная/Ванная/Спальня). Кусок стены Ванной (y=836, x 480–652) тянут вверх; линия Спальни (y=807, x 681.5–993) — на 29 см выше, продолжение.
// 9 см до линии → встаёт ровно и держится (кольцо, тонкая линия, подпись «ровно»), 11 см → идёт за пальцем, отрыв → подсказка исчезла; отпустили — контур на линии.
// Кадры 1280×800 и 375×667 «до | прилип» — при заданной TRY_SNIMKI. Без TEST_DATABASE_URL — пропуск. Запускать одним файлом (workers=1).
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

// кусок стены Ванной: y = 836, x 580–652 (между дверью и углом, середина 616); линия Спальни — y = 807
const PIECE_MID: [number, number] = [616, 836];
// нажимать — не в середине куска: у маленькой комнаты за стеной на телефоне ✎ стоит в углу и его зона нажатия накрывает середину (ЗОНА ✎ побеждает стену)
const PIECE_TAP: [number, number] = [636, 828];
const STICK_STATE = "TRO.wall&&{delta:TRO.wall.delta,stick:!!TRO.wall.stick,ring:document.querySelectorAll('[data-tr-stick]').length,line:document.querySelectorAll('[data-tr-stick-line]').length,lbl:(document.querySelector('[data-tr-wall-lbl]')||{}).textContent||''}";
type St = { delta: number; stick: boolean; ring: number; line: number; lbl: string };

for (const pr of VIEWS) {
  test(`прилипание стены · ${pr.tag}: 9 см → ровно и держится, 11 см → нет, отрыв → подсказка пропала, отпустил → контур на линии 807`, async ({ browser, request }) => {
    const ctx = await browser.newContext({ viewport: pr.viewport, hasTouch: pr.touch, isMobile: pr.touch, storageState: "e2e/cookies-seen.json" });
    const page = await ctx.newPage();
    const { id, k } = await ready(page, request);
    await page.goto(`${BASE}/try/${id}/tour?k=${k}&lang=ru&vkladka=plan&staryj=1#plan`);
    await page.locator(EDIT_OPEN).click({ timeout: 30_000 });
    await page.locator('[data-z44-tab="m"]').click();
    const dir = process.env.TRY_SNIMKI;
    const shot = async (name: string) => {
      if (!dir) return;
      await fs.mkdir(dir, { recursive: true });
      await page.evaluate(([cx, cy]) => { const svg = document.querySelector(".tr-op-wrap svg") as SVGSVGElement; const m = (0, eval)(`troToM(troTf("p0"), [${cx}, ${cy}])`) as number[]; const pt = svg.createSVGPoint(); pt.x = m[0]!; pt.y = m[1]!; const q = pt.matrixTransform(svg.getScreenCTM()!); window.scrollBy(0, q.y - window.innerHeight / 2); }, [650, 820] as [number, number]);
      await page.waitForTimeout(300);
      await page.screenshot({ path: path.join(dir, `prilip-${name}-${pr.tag}.png`) });
    };

    const view = async () => { const q = await sheetPx(page, 650, 820); await page.evaluate((y) => window.scrollBy(0, y - window.innerHeight / 2), q.y); await page.waitForTimeout(250); };
    await view();
    const at = await sheetPx(page, ...PIECE_TAP);
    await page.mouse.click(at.x, at.y);
    const sel = await gl<{ axis: string; len: number } | null>(page, "TRO.wall&&{axis:TRO.wall.wall.axis,len:Math.round(TRO.wall.piece&&TRO.wall.piece.len)}");
    expect(sel, "кусок стены Ванной выделился").toEqual({ axis: "y", len: 72 });
    // Z57: переключатель «С соседними | Только эту» целиком на экране (не обрезан слева), по умолчанию «С соседними», нажатие переключает и меняет подсказку
    const vw = pr.viewport.width, wm = page.locator("[data-tr-wmode]");
    await expect(wm).toHaveCount(2);
    for (const i of [0, 1]) { const b = await wm.nth(i).boundingBox(); expect(b, `кнопка ${i}`).not.toBeNull(); expect(b!.x, `кнопка ${i} не за левым краем`).toBeGreaterThanOrEqual(0); expect(b!.x + b!.width, `кнопка ${i} не за правым краем`).toBeLessThanOrEqual(vw); }
    await expect(page.locator('[data-tr-wmode="joint"]')).toHaveAttribute("aria-pressed", "true");
    await expect(page.locator("[data-tr-wmode-hint]")).toHaveText("Стена будет сдвигаться вместе с другими смежными стенами");
    await page.locator('[data-tr-wmode="one"]').click();
    await expect(page.locator('[data-tr-wmode="one"]')).toHaveAttribute("aria-pressed", "true");
    await expect(page.locator("[data-tr-wmode-hint]")).toHaveText("Стена будет сдвигаться независимо от других смежных стен");
    await page.locator('[data-tr-wmode="joint"]').click();
    await expect(page.locator('[data-tr-wmode="joint"]')).toHaveAttribute("aria-pressed", "true");
    await shot("1-do");

    const h = await page.locator("[data-tr-wall-h]").boundingBox();
    expect(h).not.toBeNull();
    const hx = h!.x + h!.width / 2, hy = h!.y + h!.height / 2;
    const px = await sheetPx(page, PIECE_MID[0], PIECE_MID[1] - 10);   // сколько пикселей в 10 см (по вертикали)
    const cm = (hy - px.y) / 10;
    const to = (rawCm: number) => page.mouse.move(hx, hy - rawCm * cm, { steps: 3 });   // палец поднят на rawCm вверх от линии 836
    const state = () => gl<St>(page, STICK_STATE);
    await page.mouse.move(hx, hy); await page.mouse.down();

    await to(11);                                    // линия 825, до 807 — 18 см: идёт за пальцем (шаг 5 см → 10), без подсказки
    let s = await state(); expect(s).toMatchObject({ stick: false, ring: 0, line: 0 }); expect(s.delta).toBe(-10);
    await to(18);                                    // до линии 807 — 11 см: ещё нет
    s = await state(); expect(s).toMatchObject({ stick: false, ring: 0, line: 0 }); expect(s.delta).toBe(-20);
    await to(20);                                    // до линии 9 см — встала ровно (−29)
    s = await state(); expect(s).toMatchObject({ stick: true, ring: 1, line: 1, delta: -29 }); expect(s.lbl).toBe("ровно");
    await shot("2-prilip");
    await to(25);                                    // палец дальше линии на 4 см — держится
    s = await state(); expect(s).toMatchObject({ stick: true, ring: 1, line: 1, delta: -29 });
    await to(35);                                    // за линией на 6 см — держится
    s = await state(); expect(s).toMatchObject({ stick: true, delta: -29 });
    await to(41);                                    // отрыв: от линии дальше 10 см — идёт за пальцем, подсказка пропала
    s = await state(); expect(s).toMatchObject({ stick: false, ring: 0, line: 0 }); expect(s.delta).toBe(-40);
    await shot("3-otryv");
    await to(22);                                    // вернули — снова встала
    s = await state(); expect(s).toMatchObject({ stick: true, delta: -29 });
    await page.mouse.up();

    const g = await gl<{ y: number; d: number } | null>(page, "(function(){const o=(TRG.ov||{rooms:{}}).rooms['p0-r5'];return o?{y:o.bbox.y,d:o.bbox.d}:null;})()");
    expect(g, "Ванная: верх контура лёг на линию Спальни (807)").toEqual({ y: 807, d: 311.5 });
    const hall = await gl<number[][]>(page, "TRG.ov.rooms['p0-r0'].contour");   // у стыка с Спальней нет ступеньки: правый край Прихожей кончается в углу Спальни (681,5; 807), ниши 652–681,5 нет
    expect(hall).toContainEqual([681.5, 807]);
    expect(hall.some((p) => p[0]! > 652 && p[0]! < 681.5), "ниши у стыка нет").toBe(false);
    await shot("4-otpustil");
    await ctx.close();
  });

  test(`«Только эту» · ${pr.tag}: тянется одна комната, соседи стоят → «Сохранить» → после перезагрузки так же → EN`, async ({ browser, request }) => {
    const ctx = await browser.newContext({ viewport: pr.viewport, hasTouch: pr.touch, isMobile: pr.touch, storageState: "e2e/cookies-seen.json" });
    const page = await ctx.newPage();
    const { id, k } = await ready(page, request, true);
    const url = (lang: string) => `${BASE}/try/${id}/tour?k=${k}&lang=${lang}&vkladka=plan&staryj=1#plan`;
    const open = async () => { await page.locator(EDIT_OPEN).click({ timeout: 30_000 }); await page.locator('[data-z44-tab="m"]').click();
      // в боевом туре названия комнат даёт сборка (apartment_rooms); в усечённой фикстуре их нет, а сервер требует name — задаём как в бою
      await gl<number>(page, "D.apartment_rooms.push({id:\"p0-r0\",titleRu:\"Прихожая\",titleEn:\"Hall\"})");
    };
    const dir = process.env.TRY_SNIMKI;
    const shot = async (name: string) => {
      if (!dir) return;
      await fs.mkdir(dir, { recursive: true });
      await page.evaluate(([cx, cy]) => { const svg = document.querySelector(".tr-op-wrap svg") as SVGSVGElement; const m = (0, eval)(`troToM(troTf("p0"), [${cx}, ${cy}])`) as number[]; const pt = svg.createSVGPoint(); pt.x = m[0]!; pt.y = m[1]!; const q = pt.matrixTransform(svg.getScreenCTM()!); window.scrollBy(0, q.y - window.innerHeight / 2); }, [650, 820] as [number, number]);
      await page.waitForTimeout(300);
      await page.screenshot({ path: path.join(dir, `odna-${name}-${pr.tag}.png`) });
    };
    const select = async () => {
      const q = await sheetPx(page, 650, 820); await page.evaluate((y) => window.scrollBy(0, y - window.innerHeight / 2), q.y); await page.waitForTimeout(250);
      const at = await sheetPx(page, ...PIECE_TAP); await page.mouse.click(at.x, at.y);
      expect(await gl<{ axis: string; len: number } | null>(page, "TRO.wall&&{axis:TRO.wall.wall.axis,len:Math.round(TRO.wall.piece&&TRO.wall.piece.len)}")).toEqual({ axis: "y", len: 72 });
    };
    const contours = () => gl<Record<string, number[][]>>(page, "(function(){const o={};for(const [i,r] of Object.entries((TRG.ov&&TRG.ov.rooms)||{}))o[i]=r.contour;return o;})()");
    const changed = (a: Record<string, number[][]>, b: Record<string, number[][]>) => Object.keys(b).filter((i) => JSON.stringify(a[i]) !== JSON.stringify(b[i]));
    const drag = async (downCm: number) => {
      const h = await page.locator("[data-tr-wall-h]").boundingBox(); expect(h).not.toBeNull();
      const hx = h!.x + h!.width / 2, hy = h!.y + h!.height / 2;
      const px = await sheetPx(page, PIECE_MID[0], PIECE_MID[1] + 10), cm = (px.y - hy) / 10;
      await page.mouse.move(hx, hy); await page.mouse.down(); await page.mouse.move(hx, hy + downCm * cm, { steps: 4 }); await page.mouse.up();
    };

    await page.goto(url("ru")); await open();
    const before = await contours();

    // «С соседними» (контроль): тот же жест двигает две комнаты — Ванную и ту, что за стеной
    await select(); await drag(-15);
    const joint = changed(before, await contours());
    console.log(`${pr.tag} «С соседними»: сдвинулись ${joint.join(", ")}`);
    expect(joint.length, `«С соседними»: сдвинулись ${joint.join(", ")}`).toBeGreaterThanOrEqual(2);
    await page.goto(url("ru")); await open();
    expect(changed(before, await contours()), "без «Сохранить» после перезагрузки лист прежний").toEqual([]);

    // «Только эту»: сдвигается одна комната, остальные стоят
    await select();
    await page.locator('[data-tr-wmode="one"]').click();
    await expect(page.locator('[data-tr-wmode="one"]')).toHaveAttribute("aria-pressed", "true");
    await shot("1-do");
    await drag(-15);
    const mid = await contours(), one = changed(before, mid);
    console.log(`${pr.tag} «Только эту»: сдвинулись ${one.join(", ")}`);
    expect(one.length, `«Только эту»: сдвинулись ${one.join(", ")}`).toBe(1);
    await shot("2-potyanuli");

    const posts: { room: string; contour: number[][] }[] = [];
    page.on("request", (r) => { if (r.method() === "POST" && r.url().includes("/room-edit")) posts.push(r.postDataJSON() as { room: string; contour: number[][] }); });
    await page.locator('[data-tr-op="save"]').click();
    await expect.poll(() => posts.length, { timeout: 20_000 }).toBeGreaterThan(0);
    await page.waitForTimeout(1500);
    expect(posts.map((q) => q.room), "на сервер ушла одна комната — та, что тянули").toEqual(one);
    for (const q of posts) expect(q.contour).toEqual(mid[q.room]);

    await page.goto(url("ru")); await page.reload(); await open();
    const savedNow = () => gl<Record<string, number[][] | null>>(page, "(function(){const o={};for(const [i,r] of Object.entries(TCF.rooms||{}))o[i]=r.contour;return o;})()");
    await expect.poll(async () => Object.keys(await savedNow()).length, { timeout: 15_000 }).toBeGreaterThan(0).catch(() => undefined);
    const saved = await savedNow();
    expect(Object.keys(saved), "после перезагрузки сервер держит ту же одну комнату").toEqual(one);
    for (const i of one) expect(saved[i], "контур комнаты — как после тяги").toEqual(mid[i]);
    await shot("3-posle-perezagruzki");

    await page.goto(url("en")); await open(); await select();
    await expect(page.locator('[data-tr-wmode="joint"]')).toHaveText("With neighbours");
    await expect(page.locator('[data-tr-wmode="one"]')).toHaveText("This wall only");
    await expect(page.locator("[data-tr-wmode-hint]")).toHaveText("The wall will move together with the other adjoining walls");
    await page.locator('[data-tr-wmode="one"]').click();
    await expect(page.locator("[data-tr-wmode-hint]")).toHaveText("The wall will move independently of the other adjoining walls");
    await shot("4-en");
    await ctx.close();
  });
}
