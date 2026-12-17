import { promises as fs } from "node:fs";
import { createHash } from "node:crypto";
import path from "node:path";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import postgres from "postgres";
import { TRIAL_DB, TRIAL_DORABOTKA_BASE, TRIAL_DORABOTKA_DEMO, TRIAL_ETAZHI_OWN_KEY, TRIAL_TOKEN } from "./trial-env";
// Правка плана: удалить лоджию/балкон целиком (владелец TG 7357/7402/7404/7408) — нажал внутрь лоджии → выбрана → «Удалить» → вопрос с подсветкой (красное «уйдёт», зелёное «останется»)
// → «Да, удалить» → лоджии, её окна и двери нет, стены квартиры остались → ↶ (Ctrl+Z) возвращает всё → снова удалить → «Сохранить» → после перезагрузки лоджии нет.
// Страница — НАСТОЯЩАЯ (tools/scout/flat215-demo/index.html) на своём сервере с TRIAL_DORABOTKA=1. Кадры 1280×800 и 375×667 — при заданной TRY_SNIMKI.
// План: гостиная 0–400, спальня 400–700, лоджия 700–850 (флаг outdoor; дверь на 700, ограждение-окно на 850). Без TEST_DATABASE_URL — пропуск. Запускать одним файлом (workers=1).
test.skip(!TRIAL_DB, "нужна TEST_DATABASE_URL");
test.describe.configure({ mode: "serial", timeout: 150_000 });

const BASE = TRIAL_DORABOTKA_BASE;
const OWN = TRIAL_ETAZHI_OWN_KEY;
const FX = { result: path.join(process.cwd(), "tests/fixtures/trial-lodzhiya-result.json"), plan: path.join(process.cwd(), "tests/fixtures/trial-s4-plan.json") };
const SHEET = path.join(process.cwd(), "tests/fixtures/trial-ask-sheet.jpg");
const AUTH = { Authorization: `Bearer ${TRIAL_TOKEN}` };
const VIEWS = [{ tag: "pk", viewport: { width: 1280, height: 800 }, touch: false }, { tag: "tel", viewport: { width: 375, height: 667 }, touch: true }];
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

const ip = () => `10.14.${Math.floor(Math.random() * 250)}.${Math.floor(Math.random() * 250)}`;
type Lease = { id: string; attempt: number; leaseToken: string };
type Room = { id: string; name: string; kind: string; contour: number[][]; bbox: unknown; areaM2?: number; flags?: string[] };
type Panel = { id: string; title?: string; sheet?: unknown; walls?: unknown; rooms: Room[]; openings: unknown[] };
const sha = (b: string | Buffer) => createHash("sha256").update(b).digest("hex");

async function upload(page: Page): Promise<{ id: string; k: string }> {
  await page.setExtraHTTPHeaders({ "x-forwarded-for": ip() });
  await page.goto(`${BASE}/try?lang=ru&o=${OWN}`);
  await page.locator('input[type="file"]').setInputFiles({ name: "plan-L.jpg", mimeType: "image/jpeg", buffer: await fs.readFile(SHEET) });
  await page.getByTestId("try-listing").evaluate((el, v) => { (el as HTMLInputElement).value = v; }, "без размеров");
  await page.locator("form").getByRole("button", { name: "Построить 3D" }).click();
  await page.waitForURL(new RegExp(`/try/[A-Za-z0-9_-]{22}\\?k=[A-Za-z0-9_-]{22}&lang=ru&o=${OWN}$`), { timeout: 15_000 });
  const u = new URL(page.url());
  return { id: u.pathname.split("/").pop()!, k: u.searchParams.get("k")! };
}

async function ready(page: Page, request: APIRequestContext): Promise<{ id: string; k: string }> {
  const { id, k } = await upload(page);
  const c = await request.post(`${BASE}/api/trial/worker/claim`, { headers: AUTH, data: { workerId: "e2e-lodzhiya", version: "e2e" } });
  expect(c.status()).toBe(200);
  const job = ((await c.json()) as { job: { id: string; attempt: number; leaseToken: string } | null }).job!;
  expect(job.id).toBe(id);
  const lease: Lease = { id, attempt: job.attempt, leaseToken: job.leaseToken };
  const base = JSON.parse(await fs.readFile(FX.result, "utf8")) as { panels: Panel[] } & Record<string, unknown>;
  const geo = { w: 400, d: 300, title: "Гостиная", openings: [], radiators: [] };
  const bundle = JSON.stringify({
    trial: { job_id: id, scale: "not_verified", panels: base.panels.map((p) => ({ id: p.id, title: p.title ?? null, sheet: p.sheet ?? null, walls: p.walls, openings: p.openings,
      rooms: p.rooms.map((r, j) => ({ id: `room-${j}`, src_id: r.id, name: r.name, kind: r.kind, contour: r.contour, bbox: r.bbox, areaM2: r.areaM2 ?? null, flags: r.flags ?? [] })) })) },
    room: geo, rooms_geo: { living: geo },
    apartment_rooms: [{ id: "living", furniture_state: "awaiting_check", furniture_text: "Size may be approximate." }],
    variants: [{ id: "trial-living", room_id: "living", style: "scandi", items: [], pending: false, furniture_state: "awaiting_check" }],
    feeds: {}, rules: {}, quiz: { questions: [{ id: "style" }] } });
  const pub = await request.post(`${BASE}/api/trial/worker/bundle`, { headers: AUTH, data: { ...lease, bundle, sha256: sha(bundle) } });
  expect(pub.status(), await pub.text()).toBe(200);
  const plan = JSON.parse(await fs.readFile(FX.plan, "utf8")) as unknown;
  const p = await request.post(`${BASE}/api/trial/worker/${id}/plan`, { headers: AUTH, data: { id, plan } });
  expect(p.status(), await p.text()).toBe(200);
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
const count = (page: Page, sel: string) => page.locator(`.tr-op-wrap svg ${sel}`).count();

for (const pr of VIEWS) {
  test(`удалить лоджию · ${pr.tag}: выбрать → подсветка уйдёт/останется → «Да» → нет лоджии и её окон → Ctrl+Z → снова → «Сохранить» → после перезагрузки нет`, async ({ browser, request }) => {
    const ctx = await browser.newContext({ viewport: pr.viewport, hasTouch: pr.touch, isMobile: pr.touch, storageState: "e2e/cookies-seen.json" });
    const page = await ctx.newPage();
    const { id, k } = await ready(page, request);
    const url = `${BASE}/try/${id}/tour?k=${k}&lang=ru&vkladka=plan&staryj=1#plan`;
    await page.goto(url);
    await page.locator(EDIT_OPEN).click({ timeout: 30_000 });
    await page.locator('[data-z44-tab="m"]').click();
    const dir = process.env.TRY_SNIMKI;
    const shot = async (name: string) => {
      if (!dir) return;
      await fs.mkdir(dir, { recursive: true });
      await page.evaluate(() => { const r = (document.querySelector(".tr-op-wrap svg") as SVGSVGElement).getBoundingClientRect(); window.scrollBy(0, r.top - 70); });
      await page.waitForTimeout(300);
      await page.screenshot({ path: path.join(dir, `lodzhiya-${name}-${pr.tag}.png`) });
    };
    await shot("0-plan");
    expect(await count(page, "[data-outdoor]")).toBeGreaterThan(0);

    // внутри лоджии: комната выбрана, кнопка «Удалить» доступна, обычные комнаты не выбираются
    const loggiaPt = () => sheetPx(page, 775, 70);
    { const q = await loggiaPt(); await page.mouse.click(q.x, q.y); }
    const sel = await gl<{ room: string | null; ask: boolean }>(page, "({room:TRO.room,ask:!!TRO.ask})");
    expect(sel.room).not.toBeNull();
    expect(await count(page, "[data-tr-room-sel]")).toBe(1);
    await expect(page.locator('[data-tr-op="del"]').first()).toBeEnabled();
    await shot("1-vybrana");
    const inLiving = await sheetPx(page, 200, 272);
    await page.mouse.click(inLiving.x, inLiving.y);
    expect(await gl<string | null>(page, "TRO.room")).not.toBe(sel.room);   // обычная комната тоже выбирается (TG 7402) — но это другая
    { const q = await loggiaPt(); await page.mouse.click(q.x, q.y); }

    // вопрос: красное «уйдёт» (ограждение лоджии и её проёмы), зелёное «останется» (стена со спальней)
    await page.locator('[data-tr-op="del"]').first().click();
    expect(await gl<boolean>(page, "!!TRO.ask")).toBe(true);
    expect(await count(page, "[data-tr-go]")).toBeGreaterThan(0);
    expect(await count(page, "[data-tr-keep]")).toBeGreaterThan(0);
    expect(await count(page, "[data-tr-go-op]")).toBe(2);   // дверь в лоджию и ограждение
    await shot("2-vopros");
    expect(await gl<number>(page, "Object.keys(TRO.gone).length")).toBe(0);   // до «Да» ничего не удалено
    expect(await count(page, "[data-outdoor]")).toBeGreaterThan(0);

    await page.locator('[data-tr-op="delyes"]').first().click();
    expect(await gl<number>(page, "Object.keys(TRO.gone).length")).toBe(1);
    expect(await count(page, "[data-outdoor]")).toBe(0);
    expect(await count(page, "[data-tr-go]")).toBe(0);
    const left = await gl<number>(page, "Object.values(TRO.ops).filter(o=>o&&!o.removed&&o.c0&&o.c0[0]>=695).length");
    expect(left).toBe(0);   // окон и дверей лоджии не осталось
    await shot("3-udalena");

    // Ctrl+Z возвращает лоджию и её проёмы
    await page.keyboard.press("Control+KeyZ");
    expect(await gl<number>(page, "Object.keys(TRO.gone).length")).toBe(0);
    expect(await count(page, "[data-outdoor]")).toBeGreaterThan(0);
    expect(await gl<number>(page, "Object.values(TRO.ops).filter(o=>o&&!o.removed&&o.c0&&o.c0[0]>=695).length")).toBe(2);
    await shot("4-vernuli");

    // снова удалить и сохранить: room-edit remove + opening-edit removed; черновик — без пересборки
    { const q = await loggiaPt(); await page.mouse.click(q.x, q.y); }
    await page.locator('[data-tr-op="del"]').first().click();
    await page.locator('[data-tr-op="delyes"]').first().click();
    const roomP = page.waitForResponse((r) => r.request().method() === "POST" && r.url().includes("/room-edit"));
    await page.locator('[data-tr-op="save"]').click();
    const rr = await roomP;
    expect(rr.status(), await rr.text()).toBe(200);
    const body = rr.request().postDataJSON() as { remove?: boolean; draft?: boolean; room: string };
    expect([body.remove, body.draft]).toEqual([true, true]);
    await expect.poll(() => pg`select removed from trial_room_edits where job_id = ${id}`.then((x) => x.map((r) => r.removed)), { timeout: 15_000 }).toEqual([true]);
    await expect.poll(() => pg`select count(*)::int as c from trial_opening_edits where job_id = ${id} and removed is not null and ((draft->>'removed')::boolean is true or removed)`.then((x) => x[0]!.c)).toBe(2);

    await page.goto(url);
    await page.reload();
    await page.locator(EDIT_OPEN).click({ timeout: 30_000 });
    await page.locator('[data-z44-tab="m"]').click();
    await expect.poll(() => count(page, "[data-outdoor]"), { timeout: 20_000 }).toBe(0);
    await shot("5-posle-perezagruzki");
    await ctx.close();
  });
}

// Обычная комната (TG 7402/7408): имя в вопросе, метки «Уйдёт»/«Остаётся» не налезают на имя и друг на друга, стены квартиры остаются, последнюю жилую не удалить.
for (const pr of VIEWS) {
  test(`удалить обычную комнату · ${pr.tag}: имя в вопросе → метки врозь → «Да» → стены на месте → последняя жилая не удаляется → Ctrl+Z → «Сохранить» → после перезагрузки нет`, async ({ browser, request }) => {
    const ctx = await browser.newContext({ viewport: pr.viewport, hasTouch: pr.touch, isMobile: pr.touch, storageState: "e2e/cookies-seen.json" });
    const page = await ctx.newPage();
    const { id, k } = await ready(page, request);
    const url = `${BASE}/try/${id}/tour?k=${k}&lang=ru&vkladka=plan&staryj=1#plan`;
    await page.goto(url);
    await page.locator(EDIT_OPEN).click({ timeout: 30_000 });
    await page.locator('[data-z44-tab="m"]').click();
    const dir = process.env.TRY_SNIMKI;
    const shot = async (name: string) => {
      if (!dir) return;
      await fs.mkdir(dir, { recursive: true });
      await page.evaluate(() => { const r = (document.querySelector(".tr-op-wrap svg") as SVGSVGElement).getBoundingClientRect(); window.scrollBy(0, r.top - 70); });
      await page.waitForTimeout(300);
      await page.screenshot({ path: path.join(dir, `komnata-${name}-${pr.tag}.png`) });
    };
    // пустое место пола комнаты: не у стены/проёма (≥15 px от контура) и не под подписью (зона названия/площади на телефоне — правка подписи, а не выбор комнаты)
    const floor = async (x0: number, x1: number) => {
      const a = await sheetPx(page, x0, 0), b = await sheetPx(page, x1, 300);
      const pts: [number, number][] = [];
      for (let i = 1; i < 10; i++) for (let j = 1; j < 10; j++) pts.push([i / 10, j / 10]);
      pts.sort((p, q) => Math.hypot(p[0] - 0.5, p[1] - 0.5) - Math.hypot(q[0] - 0.5, q[1] - 0.5));
      for (const [x, y] of pts) {
        const q = await sheetPx(page, x0 + (x1 - x0) * x, 300 * y);
        if (Math.min(q.x - a.x, b.x - q.x, q.y - a.y, b.y - q.y) < 15) continue;
        const free = await page.evaluate(([cx, cy]) => {
          const e = document.elementFromPoint(cx!, cy!);
          return !!e && !e.closest("[data-area],[data-area-name],[data-area-hit],text,form") && !!e.closest(".tr-op-wrap svg");
        }, [q.x, q.y]);
        if (free) return q;
      }
      throw new Error("в комнате нет свободного места для нажатия");
    };
    const living = () => floor(0, 400);
    const bedroom = () => floor(400, 700);
    const walls = () => gl<number>(page, "troPanels()[0].walls.length");
    const wallsBefore = await walls();
    // наружный контур: габарит и площадь всех комнат квартиры (вместе с пустым местом) не меняются
    const outline = () => gl<{ box: number[]; area: number }>(page, `(()=>{
      const polys=D.plan.rooms.filter(r=>!r.outdoor).map(troRoomPoly);
      const ar=P=>Math.abs(P.reduce((a,q,i)=>a+q[0]*P[(i+1)%P.length][1]-P[(i+1)%P.length][0]*q[1],0)/2);
      const xs=polys.flat().map(q=>q[0]), ys=polys.flat().map(q=>q[1]);
      return {box:[Math.min(...xs),Math.min(...ys),Math.max(...xs),Math.max(...ys)].map(v=>+v.toFixed(2)), area:+polys.reduce((a,P)=>a+ar(P),0).toFixed(2)};})()`);
    const outlineBefore = await outline();
    // нарисованные окна по комнатам (центр знака окна — у контура комнаты) и число створок дверей на плане
    const sig = () => gl<{ win: Record<string, number>; leaves: number }>(page, `(()=>{
      const svg=document.querySelector(".tr-op-wrap svg"), C=[];
      svg.querySelectorAll("polygon[data-win]").forEach(e=>{const p=e.getAttribute("points").trim().split(/\\s+/).map(s=>s.split(",").map(Number)); C.push([p.reduce((a,q)=>a+q[0],0)/p.length,p.reduce((a,q)=>a+q[1],0)/p.length]);});
      const win={}; D.plan.rooms.filter(r=>!r.ghost).forEach(r=>{const P=troRoomPoly(r); win[r.id]=C.filter(c=>trInPoly(c,P)||trPolyDist(c,P)<=0.25).length;});
      return {win, leaves:svg.querySelectorAll("line[data-leaf]").length};})()`);

    { const q = await living(); await page.mouse.click(q.x, q.y); }
    expect(await gl<string | null>(page, "TRO.room")).not.toBeNull();
    expect(await count(page, "[data-tr-room-sel]")).toBe(1);
    await shot("1-vybrana");
    const sigBefore = await sig();
    await page.locator('[data-tr-op="del"]').first().click();
    expect(await gl<boolean>(page, "!!TRO.ask")).toBe(true);
    // подсветка вопроса = то, что будет после: красным — проёмы, что уйдут; зелёным «Остаётся» — проёмы наружной стены, что останутся
    const ops = await gl<{ goWin: number; goDoor: number; keep: number; keepWin: number }>(page, `(()=>{const o=troRoomOpsIn(troRoomSel());
      return {goWin:o.go.filter(x=>x.kind==="window").length, goDoor:o.go.filter(x=>x.kind==="door").length, keep:o.keep.length, keepWin:o.keep.filter(x=>x.kind==="window").length};})()`);
    expect(ops.keepWin, "в наружной стене комнаты есть окно").toBeGreaterThan(0);
    expect(await count(page, "[data-tr-keep-op]")).toBe(ops.keep);
    expect(await count(page, "[data-tr-go-op]")).toBe(ops.goWin + ops.goDoor + (await gl<number>(page, "troRoomOpsIn(troRoomSel()).go.filter(x=>x.kind==='opening').length")));
    expect(await page.locator(".tr-op-wrap svg text", { hasText: "Остаётся" }).count(), "у каждого остающегося проёма своя подпись «Остаётся»").toBeGreaterThanOrEqual(ops.keep);
    const ask = await gl<string>(page, "troRoomInfo(troRoomSel())");
    // текст называет то, что реально уходит: двери по счёту, окно — только если уходит; нет уходящих — без скобок
    if (ops.goDoor) expect(ask).toMatch(ops.goDoor === 1 ? /вместе с дверью/ : new RegExp(`вместе с ${ops.goDoor} дверями`));
    if (ops.goWin) expect(ask).toContain("окн");
    else expect(ask).toContain("Стены и окна квартиры остаются");
    if (!ops.goDoor && !ops.goWin) expect(ask).not.toMatch(/вместе с|\(\d+\)/);
    expect(ask).not.toContain("окнами и дверями");
    // «Уйдёт» стоит у красной точки уходящего проёма: ближе к нему, чем к любому остающемуся
    if (ops.goDoor + ops.goWin) {
      const d = await page.evaluate(() => {
        const svg = document.querySelector(".tr-op-wrap svg") as SVGSVGElement;
        const T = [...svg.querySelectorAll("text")].find((e) => (e.textContent || "").trim() === "Уйдёт")!;
        const at = [+T.getAttribute("x")!, +T.getAttribute("y")!];
        const dist = (e: Element) => Math.hypot(+e.getAttribute("cx")! - at[0]!, +e.getAttribute("cy")! - at[1]!);
        const go = [...svg.querySelectorAll("[data-tr-go-op]")].map(dist), keep = [...svg.querySelectorAll("[data-tr-keep-op]")].map(dist);
        return { go: Math.min(...go), keep: keep.length ? Math.min(...keep) : 1e9 };
      });
      expect(d.go, "«Уйдёт» ближе к уходящему проёму, чем к любому остающемуся").toBeLessThan(d.keep);
    }
    // имя в вопросе — то же слово, что подпись этой комнаты на плане (ближайшая к центру комнаты строка имени)
    const nm = await page.evaluate(() => {
      const svg = document.querySelector(".tr-op-wrap svg") as SVGSVGElement;
      const r = (window as unknown as { eval: (c: string) => { x: number; y: number; w: number; d: number } }).eval("troRoomSel()");
      const cx = r.x + r.w / 2, cy = r.y + r.d / 2;
      const T = [...svg.querySelectorAll("text[x][y]")].filter((e) => { const v = (e.textContent || "").trim(); return v && !/Уйдёт|Остаётся|скоро|✎|м²/.test(v) && !e.closest("[data-tr-op-ovl]"); });
      T.sort((a, b) => Math.hypot(+a.getAttribute("x")! - cx, +a.getAttribute("y")! - cy) - Math.hypot(+b.getAttribute("x")! - cx, +b.getAttribute("y")! - cy));
      return (T[0]?.textContent || "").trim();
    });
    expect(nm).not.toBe("");
    expect(ask).toContain(`«${nm}»`);
    await expect(page.locator(".tr-op-pop")).toContainText(`«${nm}»`);
    expect(await count(page, "[data-tr-go]")).toBeGreaterThanOrEqual(0);
    expect(await gl<number>(page, "Object.keys(TRO.gone).length")).toBe(0);
    // метки не налезают друг на друга и на имя комнаты
    const boxes = await page.evaluate(() => {
      const svg = document.querySelector(".tr-op-wrap svg") as SVGSVGElement;
      const bb = (el: Element) => { const r = el.getBoundingClientRect(); return { l: r.left, t: r.top, r: r.right, b: r.bottom, txt: el.textContent || "" }; };
      const room = (svg.querySelector("[data-tr-room-sel]") as Element).getBoundingClientRect();
      // подписи вопроса и всё, что написано на плане внутри этой комнаты (имя, площадь, «скоро»)
      return [...svg.querySelectorAll("text")].map((el) => ({ el, b: bb(el) })).filter(({ el, b }) => {
        if (el.closest("[data-tr-op-ovl]")) return /Уйдёт|Остаётся/.test(b.txt);
        const cx = (b.l + b.r) / 2, cy = (b.t + b.b) / 2;
        return !!b.txt.trim() && cx >= room.left && cx <= room.right && cy >= room.top && cy <= room.bottom;
      }).map(({ b }) => b);
    });
    expect(boxes.filter((x) => /Уйдёт/.test(x.txt)).length).toBe(1);
    // подписи вопроса — только внутри удаляемой комнаты (не в соседней и не на стене)
    const out = await page.evaluate(() => {
      const svg = document.querySelector(".tr-op-wrap svg") as SVGSVGElement;
      const room = (svg.querySelector("[data-tr-room-sel]") as Element).getBoundingClientRect();
      return [...svg.querySelectorAll("[data-tr-op-ovl] text")].map((el) => ({ el, r: el.getBoundingClientRect() }))
        .filter(({ el }) => /Уйдёт|Остаётся/.test(el.textContent || ""))
        .filter(({ r }) => r.left < room.left - 1 || r.right > room.right + 1 || r.top < room.top - 1 || r.bottom > room.bottom + 1)
        .map(({ el }) => el.textContent);
    });
    expect(out, "подписи вопроса вышли за пределы удаляемой комнаты").toEqual([]);
    for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
      const a = boxes[i]!, b = boxes[j]!;
      expect(a.l >= b.r || b.l >= a.r || a.t >= b.b || b.t >= a.b, `«${a.txt}» налезает на «${b.txt}» ${JSON.stringify([a,b])}`).toBe(true);
    }
    await shot("2-vopros");
    await page.locator('[data-tr-op="delyes"]').first().click();
    expect(await gl<number>(page, "Object.keys(TRO.gone).length")).toBe(1);
    expect(await walls()).toBe(wallsBefore);   // стены квартиры остались
    expect(await outline(), "наружный контур не изменился").toEqual(outlineBefore);
    expect(await gl<number>(page, "D.plan.rooms.filter(r=>r.ghost).length")).toBe(1);   // место комнаты — пустой пол внутри контура
    expect(await gl<number>(page, "D.plan.rooms.filter(r=>r.ghost&&troRoomDelOk(r)).length")).toBe(0);   // его не выбрать
    expect(await count(page, "[data-tr-room-sel]")).toBe(0);
    // удаление одной комнаты не меняет другие: окна у всех оставшихся комнат те же, что до; створки — минус двери самой удалённой комнаты
    const sigAfter = await sig();
    expect(Object.keys(sigAfter.win).length, "оставшиеся комнаты на месте").toBeGreaterThan(1);
    expect(sigAfter.win, "окна оставшихся комнат до = после").toEqual(Object.fromEntries(Object.keys(sigAfter.win).map((id) => [id, sigBefore.win[id]])));
    expect(sigAfter.leaves, "двери оставшихся комнат до = после").toBe(sigBefore.leaves - ops.goDoor);
    await shot("3-udalena");

    // спальня — последняя жилая: «Удалить» неактивна, подсказка
    { const q = await bedroom(); await page.mouse.click(q.x, q.y); }
    expect(await gl<string>(page, "troRoomBlock(troRoomSel())")).toContain("последняя жилая");
    await expect(page.locator('[data-tr-op="del"]').first()).toBeDisabled();
    await shot("4-posledniaya");

    await page.keyboard.press("Control+KeyZ");
    expect(await gl<number>(page, "Object.keys(TRO.gone).length")).toBe(0);

    { const q = await living(); await page.mouse.click(q.x, q.y); }
    await page.locator('[data-tr-op="del"]').first().click();
    await page.locator('[data-tr-op="delyes"]').first().click();
    const roomP = page.waitForResponse((r) => r.request().method() === "POST" && r.url().includes("/room-edit"));
    await page.locator('[data-tr-op="save"]').click();
    const rr = await roomP;
    expect(rr.status(), await rr.text()).toBe(200);
    expect((rr.request().postDataJSON() as { remove?: boolean }).remove).toBe(true);
    await expect.poll(() => pg`select removed from trial_room_edits where job_id = ${id}`.then((x) => x.map((r) => r.removed)), { timeout: 15_000 }).toEqual([true]);

    await page.goto(url);
    await page.reload();
    await page.locator(EDIT_OPEN).click({ timeout: 30_000 });
    await page.locator('[data-z44-tab="m"]').click();
    await expect.poll(() => gl<number>(page, "Object.keys(troGoneIds()).length"), { timeout: 20_000 }).toBe(1);
    await shot("5-posle-perezagruzki");
    await ctx.close();
  });
}

// «Слить с соседней» (владелец TG 7408, ❓103): выбрал комнату → «Слить с соседней» → красным общая стена и дверь на ней, зелёным обе комнаты → «Да, слить» → одна комната,
// наружный контур и окна на месте → Ctrl+Z → снова → «Сохранить» (контур выжившей + удаление второй) → после перезагрузки одна комната.
for (const pr of VIEWS) {
  test(`слить с соседней · ${pr.tag}: подсветка общей стены → «Нет» ничего не меняет → «Да» → одна комната → Ctrl+Z → «Сохранить» → после перезагрузки одна`, async ({ browser, request }) => {
    const ctx = await browser.newContext({ viewport: pr.viewport, hasTouch: pr.touch, isMobile: pr.touch, storageState: "e2e/cookies-seen.json" });
    const page = await ctx.newPage();
    const { id, k } = await ready(page, request);
    const url = `${BASE}/try/${id}/tour?k=${k}&lang=ru&vkladka=plan&staryj=1#plan`;
    await page.goto(url);
    await page.locator(EDIT_OPEN).click({ timeout: 30_000 });
    await page.locator('[data-z44-tab="m"]').click();
    const dir = process.env.TRY_SNIMKI;
    const shot = async (name: string) => {
      if (!dir) return;
      await fs.mkdir(dir, { recursive: true });
      await page.evaluate(() => { const r = (document.querySelector(".tr-op-wrap svg") as SVGSVGElement).getBoundingClientRect(); window.scrollBy(0, r.top - 70); });
      await page.waitForTimeout(300);
      await page.screenshot({ path: path.join(dir, `slit-${name}-${pr.tag}.png`) });
    };
    const floor = async (x0: number, x1: number) => {
      const a = await sheetPx(page, x0, 0), b = await sheetPx(page, x1, 300);
      const pts: [number, number][] = [];
      for (let i = 1; i < 10; i++) for (let j = 1; j < 10; j++) pts.push([i / 10, j / 10]);
      pts.sort((p, q) => Math.hypot(p[0] - 0.5, p[1] - 0.5) - Math.hypot(q[0] - 0.5, q[1] - 0.5));
      for (const [x, y] of pts) {
        const q = await sheetPx(page, x0 + (x1 - x0) * x, 300 * y);
        if (Math.min(q.x - a.x, b.x - q.x, q.y - a.y, b.y - q.y) < 15) continue;
        const free = await page.evaluate(([cx, cy]) => {
          const e = document.elementFromPoint(cx!, cy!);
          return !!e && !e.closest("[data-area],[data-area-name],[data-area-hit],text,form") && !!e.closest(".tr-op-wrap svg");
        }, [q.x, q.y]);
        if (free) return q;
      }
      throw new Error("в комнате нет свободного места для нажатия");
    };
    const outline = () => gl<{ box: number[]; area: number }>(page, `(()=>{
      const polys=D.plan.rooms.filter(r=>!r.outdoor&&!r.ghost).map(troRoomPoly);
      const ar=P=>Math.abs(P.reduce((a,q,i)=>a+q[0]*P[(i+1)%P.length][1]-P[(i+1)%P.length][0]*q[1],0)/2);
      const xs=polys.flat().map(q=>q[0]), ys=polys.flat().map(q=>q[1]);
      return {box:[Math.min(...xs),Math.min(...ys),Math.max(...xs),Math.max(...ys)].map(v=>+v.toFixed(1)), area:+polys.reduce((a,P)=>a+ar(P),0).toFixed(1)};})()`);
    const winOf = () => gl<number>(page, `(()=>{const svg=document.querySelector(".tr-op-wrap svg"), P=D.plan.rooms.filter(r=>!r.outdoor&&!r.ghost).map(troRoomPoly);
      return [...svg.querySelectorAll("polygon[data-win]")].filter(e=>{const p=e.getAttribute("points").trim().split(/\\s+/).map(s=>s.split(",").map(Number)), c=[p.reduce((a,q)=>a+q[0],0)/p.length,p.reduce((a,q)=>a+q[1],0)/p.length];
        return P.some(O=>trInPoly(c,O)||trPolyDist(c,O)<=0.25);}).length;})()`);
    const live = () => gl<number>(page, "D.plan.rooms.filter(r=>!r.outdoor&&!r.ghost).length");
    const outlineBefore = await outline();
    const winBefore = await winOf();
    const liveBefore = await live();
    expect(liveBefore).toBe(2);

    { const q = await floor(0, 400); await page.mouse.click(q.x, q.y); }
    expect(await gl<string | null>(page, "TRO.room")).not.toBeNull();
    const nm = await gl<string>(page, "troRoomName(troRoomSel())");
    await expect(page.locator('[data-tr-op="merge"]').first()).toBeEnabled();
    await shot("1-vybrana");
    await page.locator('[data-tr-op="merge"]').first().click();
    expect(await gl<string | boolean>(page, "TRO.ask")).toBe("merge");
    const nb = await gl<string>(page, "troRoomName({id:troMrg().pick.id})");
    expect(nb).not.toBe(nm);
    const info = await gl<string>(page, "troMergeInfo(troMrg())");
    expect(info).toContain(`«${nm}»`);
    expect(info).toContain(`«${nb}»`);
    expect(info).toMatch(/Общая стена вместе с дверью уйдёт/);
    await expect(page.locator(".tr-op-pop")).toContainText(`Слить «${nm}» с «${nb}»?`);
    expect(await count(page, "[data-tr-mrg-wall]")).toBe(1);
    expect(await count(page, "[data-tr-mrg-op]")).toBe(1);
    expect(await count(page, "[data-tr-mrg-room]")).toBe(2);
    expect(await count(page, "[data-tr-mrg-new]")).toBe(1);
    expect(await page.locator(".tr-op-wrap svg text", { hasText: "Стена уйдёт" }).count()).toBe(1);
    expect(await gl<number>(page, "Object.keys(TRO.gone).length")).toBe(0);   // до «Да» ничего не слито
    await shot("2-vopros");

    // Delete во время вопроса не удаляет комнату
    await page.keyboard.press("Delete");
    expect(await gl<string | boolean>(page, "TRO.ask")).toBe("merge");
    expect(await gl<number>(page, "Object.keys(TRO.gone).length")).toBe(0);
    // «Нет» — всё как было
    await page.locator('[data-tr-op="mrgno"]').first().click();
    expect(await gl<boolean>(page, "!!TRO.ask")).toBe(false);
    expect(await count(page, "[data-tr-mrg-wall]")).toBe(0);
    expect(await live()).toBe(2);

    await page.locator('[data-tr-op="merge"]').first().click();
    await page.locator('[data-tr-op="mrgyes"]').first().click();
    const gone = await gl<{ into: string }[]>(page, "Object.values(TRO.gone)");
    expect(gone.length).toBe(1);
    expect(await live(), "одна комната вместо двух").toBe(1);
    expect(await count(page, "[data-tr-mrg-wall]")).toBe(0);
    expect(await outline(), "наружный контур и площадь не изменились").toEqual({ box: outlineBefore.box, area: outlineBefore.area });
    expect(await gl<number>(page, "D.plan.rooms.filter(r=>r.ghost).length"), "на месте второй комнаты нет пустого пола").toBe(0);
    expect(await gl<number>(page, "Object.values(TRO.ops).filter(o=>o&&!o.removed&&o.c0&&Math.abs(o.c0[0]-400)<=12&&o.kind==='door').length"), "дверь общей стены ушла").toBe(0);
    await shot("3-slita");
    expect(await winOf(), "окна наружных стен на месте").toBe(winBefore);
    const name = await gl<string>(page, "troRoomName({id:D.plan.rooms.find(r=>!r.outdoor&&!r.ghost).id})");
    expect(name).toBe(nm);

    await page.keyboard.press("Control+KeyZ");
    expect(await gl<number>(page, "Object.keys(TRO.gone).length")).toBe(0);
    expect(await live()).toBe(2);
    expect(await gl<number>(page, "Object.values(TRO.ops).filter(o=>o&&!o.removed&&o.c0&&Math.abs(o.c0[0]-400)<=12&&o.kind==='door').length")).toBe(1);
    expect(await winOf()).toBe(winBefore);
    await shot("4-vernuli");

    { const q = await floor(0, 400); await page.mouse.click(q.x, q.y); }
    await page.locator('[data-tr-op="merge"]').first().click();
    await page.locator('[data-tr-op="mrgyes"]').first().click();
    const posts: { room: string; remove?: boolean; contour?: number[][] }[] = [];
    page.on("request", (r) => { if (r.method() === "POST" && r.url().includes("/room-edit")) posts.push(r.postDataJSON()); });
    const done = page.waitForResponse((r) => r.request().method() === "POST" && r.url().includes("/room-edit") && !!(r.request().postDataJSON() as { remove?: boolean }).remove);
    await page.locator('[data-tr-op="save"]').click();
    expect((await done).status()).toBe(200);
    expect(posts.length).toBe(2);
    expect(posts[0]!.remove, "сперва контур выжившей").toBeUndefined();
    expect(posts[0]!.contour!.length).toBeGreaterThanOrEqual(4);
    expect(posts[1]!.remove).toBe(true);
    await expect.poll(() => pg`select removed from trial_room_edits where job_id = ${id} order by removed nulls first`.then((x) => x.map((r) => !!r.removed)), { timeout: 15_000 }).toEqual([false, true]);

    await page.goto(url);
    await page.reload();
    await page.locator(EDIT_OPEN).click({ timeout: 30_000 });
    await page.locator('[data-z44-tab="m"]').click();
    await expect.poll(live, { timeout: 20_000 }).toBe(1);
    expect(await outline()).toEqual({ box: outlineBefore.box, area: outlineBefore.area });
    expect(await gl<number>(page, "D.plan.rooms.filter(r=>r.ghost).length")).toBe(0);
    expect(await winOf()).toBe(winBefore);
    await shot("5-posle-perezagruzki");
    await ctx.close();
  });
}
