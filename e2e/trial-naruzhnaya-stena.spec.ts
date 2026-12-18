import { promises as fs } from "node:fs";
import { createHash } from "node:crypto";
import path from "node:path";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import postgres from "postgres";
import { TRIAL_DB, TRIAL_DORABOTKA_BASE, TRIAL_DORABOTKA_DEMO, TRIAL_ETAZHI_OWN_KEY, TRIAL_TOKEN } from "./trial-env";
// Внутренняя стена прихожая/гостиная (у гостиной ребро косое, как на листе владельца, TG 7895): нажал → «Удалить» → «Да» → кусок стал проёмом, а не «наружную удалить нельзя».
// Страница — НАСТОЯЩАЯ (tools/scout/flat215-demo/index.html) на сервере с TRIAL_DORABOTKA=1. Кадры — при заданной TRY_SNIMKI. Без TEST_DATABASE_URL — пропуск.
test.skip(!TRIAL_DB, "нужна TEST_DATABASE_URL");
test.describe.configure({ mode: "serial", timeout: 120_000 });

const BASE = TRIAL_DORABOTKA_BASE;
const OWN = TRIAL_ETAZHI_OWN_KEY;
const FX = { result: path.join(process.cwd(), "tests/fixtures/trial-naruzhnaya-stena-result.json"), plan: path.join(process.cwd(), "tests/fixtures/trial-s4-plan.json") };
const SHEET = path.join(process.cwd(), "tests/fixtures/trial-ask-sheet.jpg");
const AUTH = { Authorization: `Bearer ${TRIAL_TOKEN}` };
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
const sha = (b: string | Buffer) => createHash("sha256").update(b).digest("hex");

async function upload(page: Page): Promise<{ id: string; k: string }> {
  await page.setExtraHTTPHeaders({ "x-forwarded-for": ip() });
  await page.goto(`${BASE}/try?lang=ru&o=${OWN}`);
  await page.locator('input[type="file"]').setInputFiles({ name: "plan-N.jpg", mimeType: "image/jpeg", buffer: await fs.readFile(SHEET) });
  await page.getByTestId("try-listing").evaluate((el, v) => { (el as HTMLInputElement).value = v; }, "без размеров");
  await page.locator("form").getByRole("button", { name: "Построить 3D" }).click();
  await page.waitForURL(new RegExp(`/try/[A-Za-z0-9_-]{22}\\?k=[A-Za-z0-9_-]{22}&lang=ru&o=${OWN}$`), { timeout: 15_000 });
  const u = new URL(page.url());
  return { id: u.pathname.split("/").pop()!, k: u.searchParams.get("k")! };
}

async function claimJob(api: APIRequestContext, id: string): Promise<Lease> {
  const r = await api.post(`${BASE}/api/trial/worker/claim`, { headers: AUTH, data: { workerId: "e2e-naruzh", version: "e2e" } });
  expect(r.status()).toBe(200);
  const { job } = (await r.json()) as { job: { id: string; attempt: number; leaseToken: string } | null };
  expect(job?.id).toBe(id);
  return { id, attempt: job!.attempt, leaseToken: job!.leaseToken };
}

async function ready(page: Page, request: APIRequestContext): Promise<{ id: string; k: string }> {
  const { id, k } = await upload(page);
  const lease = await claimJob(request, id);
  const geo = { w: 400, d: 300, title: "Гостиная", openings: [], radiators: [] };
  const panels = (JSON.parse(await fs.readFile(FX.result, "utf8")) as { panels: unknown[] }).panels;
  const bundle = JSON.stringify({ trial: { job_id: id, scale: "not_verified", panels }, room: geo, rooms_geo: { living: geo },
    apartment_rooms: [{ id: "living", furniture_state: "awaiting_check", furniture_text: "Size may be approximate." }],
    variants: [{ id: "trial-living", room_id: "living", style: "scandi", items: [], pending: false, furniture_state: "awaiting_check" }],
    feeds: {}, rules: {}, quiz: { questions: [{ id: "style" }] } });
  const pub = await request.post(`${BASE}/api/trial/worker/bundle`, { headers: AUTH, data: { ...lease, bundle, sha256: sha(bundle) } });
  expect(pub.status(), await pub.text()).toBe(200);
  const plan = JSON.parse(await fs.readFile(FX.plan, "utf8")) as unknown;
  const p = await request.post(`${BASE}/api/trial/worker/${id}/plan`, { headers: AUTH, data: { id, plan } });
  expect(p.status(), await p.text()).toBe(200);
  const base = JSON.parse(await fs.readFile(FX.result, "utf8")) as Record<string, unknown>;
  const etazhi = { reader: "etazhi", snapshot: { name: "20261217-0400", sha256: "cc572784ba580ec4c9a20e99148cf495d86f1b186b18126544f0f38843580ddc", date: "17.12.2026 04:00" }, verdict: "ready", verdictText: "Все комнаты сошлись с листом", rules: [], scale: { status: "area", lin: 0.02 }, sheetSha: "0123456789abcdef", readAt: "2026-12-17T04:00:00Z" };
  const result = { ...base, scale: { ...(base.scale as object), status: "area", lin: 0.02 }, etazhi };
  const r = await request.post(`${BASE}/api/trial/worker/result`, { headers: AUTH, data: { ...lease, result, spentUsd: 0.1 } });
  expect(r.status(), await r.text()).toBe(200);
  return { id, k };
}

const gl = <T>(page: Page, code: string) => page.evaluate((c) => (0, eval)(c) as T, code);
const sheetPx = (page: Page, x: number, y: number) => page.evaluate(([cx, cy]) => {
  const svg = document.querySelector(".tr-op-wrap svg") as SVGSVGElement;
  const m = (0, eval)(`troToM(troTf("p0"), [${cx}, ${cy}])`) as number[];
  const pt = svg.createSVGPoint(); pt.x = m[0]!; pt.y = m[1]!;
  const q = pt.matrixTransform(svg.getScreenCTM()!);
  return { x: q.x, y: q.y };
}, [x, y] as [number, number]);

test("внутренняя стена с косым ребром соседа · ПК: нажал → «Удалить» → «Да» → проём 168 см, без «наружную удалить нельзя»", async ({ browser, request }) => {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, storageState: "e2e/cookies-seen.json" });
  const page = await ctx.newPage();
  const { id, k } = await ready(page, request);
  await page.goto(`${BASE}/try/${id}/tour?k=${k}&lang=ru&vkladka=plan&staryj=1#plan`);
  await page.locator('button[data-tr-op="open"]').click({ timeout: 30_000 });
  await page.locator('[data-z44-tab="m"]').click();
  const shot = async (name: string) => {
    const dir = process.env.TRY_SNIMKI;
    if (!dir) return;
    await fs.mkdir(dir, { recursive: true });
    await page.evaluate(([cx, cy]) => { const svg = document.querySelector(".tr-op-wrap svg") as SVGSVGElement; const m = (0, eval)(`troToM(troTf("p0"), [${cx}, ${cy}])`) as number[]; const pt = svg.createSVGPoint(); pt.x = m[0]!; pt.y = m[1]!; const q = pt.matrixTransform(svg.getScreenCTM()!); window.scrollBy(0, q.y - window.innerHeight / 2); }, [277, 820] as [number, number]);
    await page.waitForTimeout(300);
    await page.screenshot({ path: path.join(dir, `naruzhnaya-${name}-pk.png`) });
  };
  await shot("0-plan");
  const mid = await sheetPx(page, 277, 820);
  await page.mouse.click(mid.x, mid.y);
  await shot("1-vydelena");
  await page.locator('[data-tr-op="del"]').first().click();
  await page.locator('[data-tr-op="delyes"]').first().click();
  await shot("2-posle-udalit");
  const err = await gl<string>(page, "TRO.err||''");
  expect(err).toBe("");
  const op = await gl<{ kind: string; w: number } | null>(page, "(function(){const o=Object.values(TRO.ops).find(x=>x&&x.kind===\"opening\");return o?{kind:o.kind,w:Math.round(o.w)}:null;})()");
  expect(op).toEqual({ kind: "opening", w: 168 });
  await ctx.close();
});
