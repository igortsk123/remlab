import { promises as fs } from "node:fs";
import { createHash } from "node:crypto";
import path from "node:path";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import postgres from "postgres";
import { TRIAL_DB, TRIAL_DORABOTKA_BASE, TRIAL_DORABOTKA_DEMO, TRIAL_ETAZHI_OWN_KEY, TRIAL_TOKEN } from "./trial-env";
// Правка плана: косая стена (владелец TG 7339/7344) — нажал → выделилась (метка, без ручек и режимов) → «Удалить» → «Да, удалить» → кусок стал проёмом на всю длину.
// Страница — НАСТОЯЩАЯ (tools/scout/flat215-demo/index.html) на своём сервере с TRIAL_DORABOTKA=1 (порт 3003, как у trial-dorabotka-sbor). Кадры 1280×800 и 375×667 — при заданной TRY_SNIMKI.
// Две комнаты делят косую стену (300,0)–(400,100). Без TEST_DATABASE_URL — пропуск. Запускать одним файлом (workers=1).
test.skip(!TRIAL_DB, "нужна TEST_DATABASE_URL");
test.describe.configure({ mode: "serial", timeout: 120_000 });

const BASE = TRIAL_DORABOTKA_BASE;
const OWN = TRIAL_ETAZHI_OWN_KEY;
const KOSAYA = { result: path.join(process.cwd(), "tests/fixtures/trial-kosaya-stena-result.json"), plan: path.join(process.cwd(), "tests/fixtures/trial-s4-plan.json") };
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
async function ready(page: Page, request: APIRequestContext, fx = KOSAYA): Promise<{ id: string; k: string }> {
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
  return { id, k };
}

const EDIT_OPEN = 'button[data-tr-op="open"]';
const gl = <T>(page: Page, code: string) => page.evaluate((c) => (0, eval)(c) as T, code);
/** Точка листа (см панели p0) → пиксели окна, как её рисует страница. */
const sheetPx = (page: Page, x: number, y: number) => page.evaluate(([cx, cy]) => {
  const svg = document.querySelector(".tr-op-wrap svg") as SVGSVGElement;
  const m = (0, eval)(`troToM(troTf("p0"), [${cx}, ${cy}])`) as number[];
  const pt = svg.createSVGPoint(); pt.x = m[0]!; pt.y = m[1]!;
  const q = pt.matrixTransform(svg.getScreenCTM()!);
  return { x: q.x, y: q.y };
}, [x, y] as [number, number]);


for (const pr of VIEWS) {
  test(`косая стена · ${pr.tag}: нажал → выделилась без ручек → «Удалить» → «Да» → проём на всю длину (RU)`, async ({ browser, request }) => {
    const ctx = await browser.newContext({ viewport: pr.viewport, hasTouch: pr.touch, isMobile: pr.touch, storageState: "e2e/cookies-seen.json" });
    const page = await ctx.newPage();
    const { id, k } = await ready(page, request);
    await page.goto(`${BASE}/try/${id}/tour?k=${k}&lang=ru&vkladka=plan&staryj=1#plan`);
    await page.locator(EDIT_OPEN).click({ timeout: 30_000 });
    await page.locator('[data-z44-tab="m"]').click();
    await page.evaluate(() => { const r = (document.querySelector(".tr-op-wrap svg") as SVGSVGElement).getBoundingClientRect(); window.scrollBy(0, r.top - 90); });
    const shot = async (name: string) => {
      const dir = process.env.TRY_SNIMKI;
      if (!dir) return;
      await fs.mkdir(dir, { recursive: true });
      await page.waitForTimeout(300);
      await page.screenshot({ path: path.join(dir, `kosaya-${name}-${pr.tag}.png`) });
    };
    await shot("0-plan");

    const mid = await sheetPx(page, 350, 50);
    await page.mouse.click(mid.x, mid.y);
    const w = await gl<{ slant: boolean; len: number; err: string; hand: number } | null>(page, "TRO.wall&&{slant:!!(TRO.wall.piece&&TRO.wall.piece.slant),len:Math.round(TRO.wall.piece&&TRO.wall.piece.len),err:TRO.err||\"\",hand:document.querySelectorAll(\"[data-tr-wall-h]\").length}");
    expect(w).toEqual({ slant: true, len: 141, err: "", hand: 0 });
    await shot("1-vydelena");
    await page.locator('[data-tr-op="del"]').first().click();
    await shot("2-vopros");
    await page.locator('[data-tr-op="delyes"]').first().click();
    const op = await gl<{ kind: string; w: number } | null>(page, "(function(){const o=Object.values(TRO.ops).find(x=>x&&x.kind===\"opening\");return o?{kind:o.kind,w:Math.round(o.w)}:null;})()");
    expect(op).toEqual({ kind: "opening", w: 141 });
    await shot("3-udalena");
    await ctx.close();
  });
}

const ZHIVOJ = { result: path.join(process.cwd(), "tests/fixtures/trial-kosaya-stena-zhivoj-result.json"), plan: KOSAYA.plan };

for (const pr of VIEWS) {
  test(`косая стена на живом листе сотни v17 (Прихожая/Гардеробная) · ${pr.tag}: удалил → стены нет ни белой, ни серой → «Сохранить» принято → после перезагрузки стены нет`, async ({ browser, request }) => {
    const ctx = await browser.newContext({ viewport: pr.viewport, hasTouch: pr.touch, isMobile: pr.touch, storageState: "e2e/cookies-seen.json" });
    const page = await ctx.newPage();
    const { id, k } = await ready(page, request, ZHIVOJ);
    const url = `${BASE}/try/${id}/tour?k=${k}&lang=ru&vkladka=plan&staryj=1#plan`;
    await page.goto(url);
    await page.locator(EDIT_OPEN).click({ timeout: 30_000 });
    await page.locator(`[data-z44-tab="m"]`).click();
    const dir = process.env.TRY_SNIMKI;
    const shot = async (name: string) => {
      if (!dir) return;
      await fs.mkdir(dir, { recursive: true });
      await page.evaluate(([cx, cy]) => { const svg = document.querySelector(".tr-op-wrap svg") as SVGSVGElement; const m = (0, eval)(`troToM(troTf("p0"), [${cx}, ${cy}])`) as number[]; const pt = svg.createSVGPoint(); pt.x = m[0]!; pt.y = m[1]!; const q = pt.matrixTransform(svg.getScreenCTM()!); window.scrollBy(0, q.y - window.innerHeight / 2); }, [262.2, 880.2] as [number, number]);
      await page.waitForTimeout(300);
      await page.screenshot({ path: path.join(dir, `kosaya-zhivoj-${name}-${pr.tag}.png`) });
    };
    await shot("0-plan");
    const mid = await sheetPx(page, 262.2, 880.2);
    await page.mouse.click(mid.x, mid.y);
    const w = await gl<{ slant: boolean; len: number; err: string } | null>(page, "TRO.wall&&{slant:!!(TRO.wall.piece&&TRO.wall.piece.slant),len:Math.round(TRO.wall.piece&&TRO.wall.piece.len),err:TRO.err||\"\"}");
    expect(w).toEqual({ slant: true, len: 125, err: "" });
    const piece = await gl<{ A: number[]; B: number[] }>(page, "({A:TRO.wall.piece.A,B:TRO.wall.piece.B})");
    await shot("1-vydelena");
    await page.locator(`[data-tr-op="del"]`).first().click();
    await page.locator(`[data-tr-op="delyes"]`).first().click();
    await shot("2-udalena");
    // на месте удалённой стены — ПИКСЕЛИ кадра (не атрибуты элементов): пол комнат #FBFAF7, ни серого (стена), ни белого (проём);
    // вся полоса, не одна точка: на оси и на краях (±9 см по нормали; стена здесь 20 см), в трети, середине и двух третях длины
    const [pa, pb] = [piece.A, piece.B] as [number[], number[]];
    const dx = pb[0]! - pa[0]!, dy = pb[1]! - pa[1]!, dl = Math.hypot(dx, dy), nx = -dy / dl, ny = dx / dl;
    const band = async (when: string) => {
      const mid = await sheetPx(page, 262.2, 880.2);
      await page.evaluate((y) => window.scrollBy(0, y - window.innerHeight / 2), mid.y);
      await page.waitForTimeout(300);
      const pts: { t: number; s: number; x: number; y: number }[] = [];
      for (const t of [0.33, 0.5, 0.67]) for (const s of [-9, 0, 9]) pts.push({ t, s, ...(await sheetPx(page, pa[0]! + dx * t + nx * s, pa[1]! + dy * t + ny * s)) });
      const bad = async () => {
        const png = (await page.screenshot()).toString("base64");
        const px = await page.evaluate(async ([b64, list]) => {
          const img = new Image(); img.src = "data:image/png;base64," + b64; await img.decode();
          const c = document.createElement("canvas"); c.width = img.width; c.height = img.height;
          const g = c.getContext("2d")!; g.drawImage(img, 0, 0);
          const k = img.width / window.innerWidth;
          return (list as { x: number; y: number }[]).map((p) => Array.from(g.getImageData(Math.round(p.x * k), Math.round(p.y * k), 1, 1).data.slice(0, 3)));
        }, [png, pts] as [string, typeof pts]);
        // серая стена (88,94,88) даёт сотни; допуск 24 — лишь на сглаживание кромки у соседних стен (на 375 полоса 2–4 px)
        return pts.map((p, i) => ({ p, c: px[i]!, dev: px[i]!.reduce((a, v, j) => a + Math.abs(v - [251, 250, 247][j]!), 0) })).filter((r) => r.dev > 24).map((r) => `t=${r.p.t} s=${r.p.s}: ${r.c}`);
      };
      let n = 0, left = await bad();
      for (; left.length && n < 20; n++) { await page.waitForTimeout(500); left = await bad(); }
      console.log(`${pr.tag} ${when}: проверок до чистого кадра — ${n}`);
      expect(left, `${when}: на месте стены должен быть пол комнаты #FBFAF7 — не белый и не серый`).toEqual([]);
    };
    await band("после удаления");
    const resP = page.waitForResponse((r) => r.request().method() === "POST" && r.url().includes("/opening-edit"));
    await page.locator(`[data-tr-op="save"]`).click();
    const res = await resP;
    expect(res.status(), await res.text()).toBe(200);
    const body = res.request().postDataJSON() as { ops: { kind: string; removed: boolean; w_cm: number }[] };
    expect(body.ops.map((o) => [o.kind, Math.round(o.w_cm), o.removed])).toEqual([["opening", 125, false]]);
    await page.goto(url);
    await page.reload();
    await page.locator(EDIT_OPEN).click({ timeout: 30_000 });
    await page.locator(`[data-z44-tab="m"]`).click();
    await shot("3-posle-perezagruzki");
    await band("после перезагрузки");
    await ctx.close();
  });
}
