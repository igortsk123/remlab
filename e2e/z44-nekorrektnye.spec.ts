// Служебная страница «Некорректные планировки» (Z44 К14): настоящий сервер `next start` на тестовой базе (TEST_DATABASE_URL) и своём томе заданий;
// случаи кладутся прямо в таблицу К13 и в папку тома. Модель не зовётся. Кадры: Z44_KADRY=<папка>. Нужна сборка (`pnpm build`), как остальным e2e.

import { spawn, type ChildProcess } from "node:child_process";
import { createHmac } from "node:crypto";
import { copyFileSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import postgres from "postgres";

const DB = process.env.TEST_DATABASE_URL;
const PORT = Number(process.env.Z44_E2E_PORT) || 3008;
const BASE = `http://127.0.0.1:${PORT}`;
const SECRET = "e2e-z44-review-secret-0123456789";
const COOKIE = createHmac("sha256", SECRET).update("mesh-review-ok").digest("hex");
const KADRY = process.env.Z44_KADRY;
const FIX = (n: string) => path.resolve("tests/fixtures/z44-nekorrektnye", n);

const JOB = { poln: "Z44K14poln0000000000AA", dve: "Z44K14dve00000000000BB", razobr: "Z44K14razobr00000000CC" };
const FOTO = (j: string) => `${j}.jpg`;
const T = { poln: "2026-12-17T13:55:00Z", dve: "2026-12-17T11:20:00Z", razobr: "2026-12-16T09:05:00Z" };

test.skip(!DB, "нужна тестовая база (TEST_DATABASE_URL)");
test.describe.configure({ mode: "serial" });

let server: ChildProcess;
let vol = "";
let pg: ReturnType<typeof postgres>;

const box = (n: number, x1: number, y1: number, x2: number, y2: number) => ({ n, uroven: "L0", oblast_m: { x1, y1, x2, y2 } });

function journal(job: string, n: number, meta: object | null): void {
  const d = path.join(vol, job, "nekorrektna", `dorabotka-${n}`);
  mkdirSync(d, { recursive: true });
  if (!meta) return;
  writeFileSync(path.join(d, "08-meta.json"), JSON.stringify(meta));
  copyFileSync(FIX("07-otchet-sliyaniya.json"), path.join(d, "07-otchet-sliyaniya.json"));
  copyFileSync(FIX("03-ramki.json"), path.join(d, "03-ramki.json"));
}

function versii(job: string, which: (0 | 1 | 2)[]) {
  mkdirSync(path.join(vol, job, "nekorrektna"), { recursive: true });
  const posle = JSON.parse(readFileSync(FIX("plan-posle.json"), "utf8")) as { levels: { furniture: unknown[] }[] };
  const dva = structuredClone(posle);
  dva.levels[0]!.furniture = dva.levels[0]!.furniture.slice(6);
  const files = [readFileSync(FIX("plan-do.json"), "utf8"), JSON.stringify(posle), JSON.stringify(dva)];
  return which.map((nomer) => {
    writeFileSync(path.join(vol, job, "nekorrektna", `versiya-${nomer}.json`), files[nomer]!);
    return { nomer, podpis: (["iskhodnaya", "pervaya", "vtoraya"] as const)[nomer], version: nomer + 1, plan_path: `nekorrektna/versiya-${nomer}.json` };
  });
}

async function seed(): Promise<void> {
  await pg`delete from trial_nekorrektnye`;
  await pg`delete from trial_jobs where id like 'Z44K14%'`;
  for (const job of Object.values(JOB)) {
    await pg`insert into trial_jobs (id, status, stage, input_mime, input_bytes, input_path) values (${job}, 'done', 'done', 'image/jpeg', 1000, ${job === JOB.razobr ? null : FOTO(job)})`;
    if (job !== JOB.razobr) copyFileSync(FIX("list.jpg"), path.join(vol, FOTO(job)));
  }
  journal(JOB.poln, 1, { itog: "prinyato", vremya: "2026-12-17 13:10" });
  journal(JOB.poln, 2, { itog: "sboj", prichina: "Нейросеть не ответила вовремя" });
  const poln = {
    versii: versii(JOB.poln, [0, 1, 2]),
    dorabotki: [
      { nomer: 1, oblasti: [box(1, 4.99, 7.92, 7.72, 11.56), box(2, 0.2, 0.7, 3, 3)], sostoyanie: "gotovo", result_version: 2, zhurnal_dir: "nekorrektna/dorabotka-1" },
      { nomer: 2, oblasti: [{ n: 1, uroven: null, oblast_m: "ves_plan" }], sostoyanie: "gotovo", result_version: 3, zhurnal_dir: "nekorrektna/dorabotka-2" },
    ],
    foto: { path: FOTO(JOB.poln) }, vybrano_nomer: 2,
  };
  const dve = {
    versii: versii(JOB.dve, [0, 1]),
    dorabotki: [
      { nomer: 1, oblasti: [box(1, 3, 0.2, 6.9, 6.4)], sostoyanie: "gotovo", result_version: 2, zhurnal_dir: null },
      { nomer: 2, oblasti: [box(1, 5, 8, 7, 11)], sostoyanie: "sboj", result_version: null, zhurnal_dir: null },
    ],
    foto: { path: FOTO(JOB.dve) }, vybrano_nomer: 1, zhurnal: "net",
  };
  const razobr = {
    versii: versii(JOB.razobr, [0]), dorabotki: [], foto: { path: null }, vybrano_nomer: 0, zhurnal: "net",
  };
  const ins = (job: string, at: string, vyb: number, status: string, note: string | null, snimok: object) =>
    pg`insert into trial_nekorrektnye (job_id, created_at, status, note, razobrana_at, vybrano_nomer, snimok)
       values (${job}, ${at}, ${status}, ${note}, ${status === "razobrana" ? "2026-12-16T10:00:00Z" : null}, ${vyb}, ${pg.json(snimok as never)})`;
  await ins(JOB.razobr, T.razobr, 0, "razobrana", "рамки не по тому этажу — не наш случай", razobr);
  await ins(JOB.dve, T.dve, 1, "novaya", null, dve);
  await ins(JOB.poln, T.poln, 2, "novaya", null, poln);
}

test.beforeAll(async ({}, info) => {
  test.setTimeout(180_000);
  vol = path.resolve(info.project.outputDir, `z44-k14-${info.workerIndex}-${Date.now()}`);
  mkdirSync(vol, { recursive: true });
  pg = postgres(DB!, { max: 2 });
  server = spawn("node_modules/.bin/next", ["start", "-p", String(PORT)], {
    stdio: "ignore",
    env: { ...process.env, DATABASE_URL: DB!, TRIAL_DIR: vol, MESH_REVIEW_SECRET: SECRET, REMLAB_FAKE_AI: "1" },
  });
  for (let i = 0; i < 120; i++) {
    if ((await fetch(`${BASE}/lab/z44-nekorrektnye`).catch(() => null))?.ok) return;
    await new Promise((r) => setTimeout(r, 1000));
  }
  throw new Error("сервер не поднялся");
});

test.afterAll(async () => {
  server?.kill("SIGTERM");
  await pg?.end({ timeout: 2 });
});

test.use({ storageState: { cookies: [], origins: [{ origin: BASE, localStorage: [{ name: "remlab-cookies", value: "ok" }] }] } });

async function enter(page: Page): Promise<void> {
  await page.context().addCookies([{ name: "mesh_review", value: COOKIE, url: BASE }]);
}
const shot = async (page: Page, name: string) => { if (KADRY) await page.screenshot({ path: path.join(KADRY, `${name}.png`), fullPage: true }); };

for (const [vid, size] of [["pk", { width: 1366, height: 900 }], ["tel375", { width: 375, height: 667 }]] as const) {
  test.describe(vid, () => {
    test.use({ viewport: size });
    test.beforeAll(seed);

    test("без куки — вход, данные и ручки закрыты, поисковикам нельзя", async ({ page, request }) => {
      await page.goto(`${BASE}/lab/z44-nekorrektnye`);
      await expect(page.getByTestId("z44-schetchik")).toHaveCount(0);
      await expect(page.locator('input[type="password"]')).toBeVisible();
      expect((await request.get(`${BASE}/api/lab/z44-nekorrektnye/${"0".repeat(8)}-0000-4000-8000-${"0".repeat(12)}/foto`)).status()).toBe(401);
      expect((await request.post(`${BASE}/api/lab/z44-nekorrektnye/${"0".repeat(8)}-0000-4000-8000-${"0".repeat(12)}`, { data: { note: "x" } })).status()).toBe(401);
      expect(await page.locator('meta[name="robots"]').getAttribute("content")).toContain("noindex");
      await shot(page, `${vid}-0-vhod`);
    });

    test("новый случай: номер, время по Лондону, id, лист и три плана с рамками", async ({ page }) => {
      await enter(page);
      await page.goto(`${BASE}/lab/z44-nekorrektnye`);
      await expect(page.getByTestId("z44-schetchik")).toHaveText("новых 2 / разобрано 1");
      const sl = page.getByTestId("z44-sluchay");
      await expect(sl).toContainText("№ 3");
      await expect(sl).toContainText("(Лондон)");
      await expect(sl).toContainText("17 декабря 2026");
      await expect(sl).toContainText("13:55");
      await expect(sl).toContainText(JOB.poln);
      await expect(page.getByTestId("z44-nom")).toContainText("случай 1 из 2");
      await expect(page.getByTestId("z44-foto")).toBeVisible();
      expect(await page.getByTestId("z44-foto").evaluate((i: HTMLImageElement) => i.complete && i.naturalWidth > 0)).toBe(true);
      for (const [n, podpis] of [[0, "Исходная"], [1, "1-я исправленная"], [2, "2-я исправленная"]] as const) {
        await expect(page.getByTestId(`z44-versiya-${n}`)).toContainText(podpis);
        await expect(page.getByTestId(`z44-versiya-${n}`).locator("svg")).toHaveCount(1);
      }
      await expect(page.getByTestId("z44-versiya-0").locator("[data-ramka]")).toHaveCount(0);
      await expect(page.getByTestId("z44-versiya-1").locator("[data-ramka]")).toHaveCount(2);
      await expect(page.getByTestId("z44-versiya-2").locator("[data-ramka]")).toHaveCount(1);
      await expect(page.getByTestId("z44-derzhal")).toHaveCount(1);
      await expect(page.getByTestId("z44-versiya-2").getByTestId("z44-derzhal")).toBeVisible();
      await expect(page.getByTestId("z44-zaglushka")).toHaveCount(0);
      // журнал: итог, причина без слова «нейросеть»
      await expect(page.getByTestId("z44-pravka-1")).toContainText("принято: правка слита в план");
      await expect(page.getByTestId("z44-pravka-1")).toContainText("изменено элементов: 1");
      await expect(page.getByTestId("z44-pravka-2")).toContainText("система не ответила вовремя");
      await expect(page.getByTestId("z44-pravka-2")).toContainText("весь план");
      expect(((await page.locator("body").innerText()).toLowerCase())).not.toContain("нейросет");
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
      await shot(page, `${vid}-1-polnyj-sluchaj`);
    });

    test("стрелки: вперёд — случай с двумя версиями и серой заглушкой; на краях неактивны", async ({ page }) => {
      await enter(page);
      await page.goto(`${BASE}/lab/z44-nekorrektnye`);
      await expect(page.getByTestId("z44-nazad")).toHaveAttribute("aria-disabled", "true");
      await page.getByTestId("z44-vpered").click();
      await expect(page.getByTestId("z44-nom")).toContainText("случай 2 из 2");
      await expect(page.getByTestId("z44-sluchay")).toContainText("№ 2");
      await expect(page.getByTestId("z44-sluchay")).toContainText("11:20");
      await expect(page.getByTestId("z44-vpered")).toHaveAttribute("aria-disabled", "true");
      await expect(page.getByTestId("z44-versiya-2").getByTestId("z44-zaglushka")).toHaveText("правка не дала результата");
      await expect(page.getByTestId("z44-versiya-1").getByTestId("z44-derzhal")).toBeVisible();
      await expect(page.getByTestId("z44-versiya-1").locator("svg")).toHaveCount(1);
      await expect(page.getByTestId("z44-pravka-2")).toContainText("не получилось");
      await expect(page.getByTestId("z44-pravka-2")).toContainText("Журнала правки на этом томе нет");
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
      await shot(page, `${vid}-2-dve-versii`);
      await page.getByTestId("z44-nazad").click();
      await expect(page.getByTestId("z44-nom")).toContainText("случай 1 из 2");
    });

    test("разобранные: заметка видна, листа-фото нет — пометка, одна версия", async ({ page }) => {
      await enter(page);
      await page.goto(`${BASE}/lab/z44-nekorrektnye?f=razobrany`);
      await expect(page.getByTestId("z44-sluchay")).toHaveAttribute("data-status", "razobrana");
      await expect(page.getByTestId("z44-zametka")).toContainText("рамки не по тому этажу");
      await expect(page.getByTestId("z44-foto-net")).toBeVisible();
      await expect(page.getByTestId("z44-versiya-1").getByTestId("z44-zaglushka")).toBeVisible();
      await expect(page.getByTestId("z44-versiya-2").getByTestId("z44-zaglushka")).toBeVisible();
      await expect(page.getByTestId("z44-derzhal")).toHaveCount(1);
      await expect(page.getByTestId("z44-razobrano")).toHaveCount(0);
      await shot(page, `${vid}-3-razobrannyj`);
    });

    test("«Разобрано» + заметка: счётчик, база, повтор не меняет заметку", async ({ page, request }) => {
      await enter(page);
      await page.goto(`${BASE}/lab/z44-nekorrektnye`);
      await page.getByTestId("z44-zametka-pole").fill("правка 2 не слилась — проверить причину");
      await page.getByTestId("z44-razobrano").click();
      await expect(page.getByTestId("z44-schetchik")).toHaveText("новых 1 / разобрано 2");
      const [row] = await pg`select status, note, razobrana_at from trial_nekorrektnye where job_id = ${JOB.poln}`;
      expect(row).toMatchObject({ status: "razobrana", note: "правка 2 не слилась — проверить причину" });
      expect(row!.razobrana_at).toBeTruthy();
      const id = (await pg`select id from trial_nekorrektnye where job_id = ${JOB.poln}`)[0]!.id as string;
      const again = await page.request.post(`${BASE}/api/lab/z44-nekorrektnye/${id}`, { data: { note: "другая" }, headers: { cookie: `mesh_review=${COOKIE}` } });
      expect(await again.json()).toMatchObject({ ok: true, repeated: true });
      expect((await pg`select note from trial_nekorrektnye where id = ${id}::uuid`)[0]!.note).toBe("правка 2 не слилась — проверить причину");
      const bad = await request.post(`${BASE}/api/lab/z44-nekorrektnye/${id}`, { data: { note: 5 }, headers: { cookie: `mesh_review=${COOKIE}` } });
      expect(bad.status()).toBe(400);
      await page.goto(`${BASE}/lab/z44-nekorrektnye?f=razobrany`);
      await expect(page.getByTestId("z44-nom")).toContainText("случай 1 из 2");
      await page.goto(`${BASE}/lab/z44-nekorrektnye?f=vse`);
      await expect(page.getByTestId("z44-nom")).toContainText("из 3");
      await shot(page, `${vid}-4-posle-razobrano`);
    });

    test("лист: чужой id и не-uuid — 404, свой — картинка", async ({ page }) => {
      await enter(page);
      const h = { cookie: `mesh_review=${COOKIE}` };
      expect((await page.request.get(`${BASE}/api/lab/z44-nekorrektnye/..%2F..%2Fetc/foto`, { headers: h })).status()).toBe(404);
      expect((await page.request.get(`${BASE}/api/lab/z44-nekorrektnye/${"1".repeat(8)}-1111-4111-8111-${"1".repeat(12)}/foto`, { headers: h })).status()).toBe(404);
      const id = (await pg`select id from trial_nekorrektnye where job_id = ${JOB.dve}`)[0]!.id as string;
      const r = await page.request.get(`${BASE}/api/lab/z44-nekorrektnye/${id}/foto`, { headers: h });
      expect(r.status()).toBe(200);
      expect(r.headers()["content-type"]).toBe("image/jpeg");
      expect(r.headers()["x-robots-tag"]).toContain("noindex");
    });
  });
}
