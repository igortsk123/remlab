// «Доработать»: страница на НАСТОЯЩИХ ручках `/api/etazhi/dorabotka` (T-20261208-43). Свой сервер `next start` с ETAZHI_DORABOTKA=1,
// проверочными ключами и пустой очередью. Страница — копия листалки, отдаётся перехватом на адресе того же сервера (чтобы Origin был
// свой, как на сайте); всё под /api/ идёт в сервер как есть. Воркер понарошку: берёт задание и отвечает через настоящую ручку воркера.
// Модель не зовётся, база не нужна. Кадры: ETAZHI_KADRY=<папка>. Нужна сборка (`pnpm build`), как остальным e2e.

import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import path from "node:path";

import { expect, test as base, type APIRequestContext, type Page } from "@playwright/test";

import CFG from "../lib/etazhi/dorabotka.json";
import { fajly, ITOG, LISTY } from "./etazhi-dorabotka/listy";

const PORT = Number(process.env.ETAZHI_E2E_PORT) || 3007;
const BASE = `http://127.0.0.1:${PORT}`;
const STRANICA = Object.keys(CFG.stranicy)[0]!;               // сайт принимает только названные страницы
const KEY = "E2eDorabotkaOwnerKey0123456789abcdefg";
const TOKEN = "e2e-dorabotka-worker-token-0123456789";
const API = `${BASE}/api/etazhi/dorabotka`;
const KADRY = process.env.ETAZHI_KADRY;
const TIPY: Record<string, string> = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".json": "application/json", ".svg": "image/svg+xml" };
const [ODIN, DVA] = LISTY;

let server: ChildProcess;
let sajt = "";
let dannye = "";
let proshlye = 0;

// Свой адрес на каждую проверку: без базы сервер считает чтения в памяти (120 в минуту с адреса), а проверки идут намного чаще человека.
let adresov = 0;
const test = base.extend({
  extraHTTPHeaders: async ({}, otdat) => { await otdat({ "x-forwarded-for": `10.43.0.${++adresov}` }); },
});

// один сервер и одна очередь на все проверки файла — идут по очереди
test.describe.configure({ mode: "serial" });

test.beforeAll(async ({ request }, info) => {
  test.setTimeout(180_000);
  const koren = path.resolve(info.project.outputDir, `etazhi-ruchki-${info.workerIndex}-${Date.now()}`);
  sajt = path.join(koren, "sajt");
  dannye = path.join(koren, "dannye");
  mkdirSync(sajt, { recursive: true });
  copyFileSync("e2e/etazhi-dorabotka/listalka.html", path.join(sajt, "index.html"));
  execFileSync("node", ["tools/etazhi-stranica/sobrat.mjs", "--site", sajt]);
  server = spawn("node_modules/.bin/next", ["start", "-p", String(PORT)], {
    stdio: "ignore",
    env: { ...process.env, ETAZHI_DORABOTKA: "1", TRIAL_OWN_KEY: KEY, TRIAL_WORKER_TOKEN: TOKEN, TRIAL_DIR: dannye, REMLAB_FAKE_AI: "1" },
  });
  await expect.poll(async () => (await request.get(`${API}?o=${KEY}&stranica=${STRANICA}`).catch(() => null))?.status(), { timeout: 120_000 }).toBe(200);
});

test.afterAll(() => { server?.kill(); });

/** Пустая очередь для следующей проверки: прежняя отодвигается в сторону. */
test.beforeEach(() => {
  const ochered = path.join(dannye, "etazhi-dorabotka");
  if (existsSync(ochered)) renameSync(ochered, `${ochered}-${++proshlye}`);
});

// ── сервер: то, что делают «другие вкладки» и воркер ────────────────────────────────────────────────────

type Zadanie = { id: string; lease: string; list: string; baza: number; uroven: string | null; oblast: unknown; tekst: string };
const bearer = { authorization: `Bearer ${TOKEN}` };

async function lista(r: APIRequestContext, list: string) {
  return (await r.get(`${API}?o=${KEY}&stranica=${STRANICA}&list=${list}`)).json() as Promise<{
    tekushaya: number; limit: string | null; istoriya: { id: string; status: string; reshenie: string | null; baza: number; uroven: string | null; oblast: unknown; tekst: string; pered_novoj: boolean }[];
  }>;
}
const poslednee = async (r: APIRequestContext, list: string) => (await lista(r, list)).istoriya.at(-1)!;

async function vzyat(r: APIRequestContext): Promise<Zadanie> {
  const j = (await (await r.get(`${API}/worker`, { headers: bearer })).json()) as { zadanie: Zadanie | null };
  expect(j.zadanie, "воркеру нечего взять").not.toBeNull();
  return j.zadanie!;
}
const otvetit = (r: APIRequestContext, z: Zadanie, versiya: number | null) => r.post(`${API}/worker`, {
  headers: bearer,
  data: versiya
    ? { ishod: "gotovo", id: z.id, lease: z.lease, versiya, plan: ITOG.plan, result: ITOG.result, vne: { n: 0, elementy: [] }, izmeneniya: ITOG.izmeneniya, zametki: "", sek: 1 }
    : { ishod: "otkaz", id: z.id, lease: z.lease, prichina: "проверка: лист не собрался" },
});
const vorker = async (r: APIRequestContext, versiya: number | null) => expect((await otvetit(r, await vzyat(r), versiya)).status()).toBe(200);

let zaprosov = 0;
/** Запрос из другой вкладки — мимо этой страницы. */
async function izDrugojVkladki(r: APIRequestContext, list: string, baza = 1) {
  const o = await r.post(`${API}?o=${KEY}`, {
    data: { stranica: STRANICA, list, baza, uroven: null, oblast: "ves_plan", tekst: "запрос из другой вкладки", request_id: `e2e-drugaya-${++zaprosov}` },
  });
  expect(o.status()).toBe(201);
  return ((await o.json()) as { id: string }).id;
}

/** Записи прямо в очередь — то, что иначе ждать часами (срок, суточный потолок). */
function posadit(n: number, list: string, status: string, minutNazad: number, reshenie: string | null) {
  const dir = path.join(dannye, "etazhi-dorabotka");
  mkdirSync(dir, { recursive: true });
  for (let i = 0; i < n; i++) {
    const id = `posazheno${String(i).padStart(3, "0")}`.padEnd(22, "x")   // номер задания — 22 знака, иначе сервер пропустит файл;
    const at = new Date(Date.now() - minutNazad * 60_000).toISOString();
    writeFileSync(path.join(dir, `${id}.json`), JSON.stringify({
      id, requestId: `posazheno-${i}`, stranica: STRANICA, list, baza: 1, uroven: null, oblast: "ves_plan", tekst: "давний запрос", status, createdAt: at, updatedAt: at,
      attempts: 0, lease: null, leaseUntil: null, prichina: null, itog: null, reshenie, peredNovoj: false, kto: "владелец",
    }));
  }
}

// ── страница ────────────────────────────────────────────────────────────────────────────────────────────

async function otkryt(page: Page, o: { key?: string; list?: number } = {}) {
  const vydumannye = fajly();
  await page.route(`${BASE}/${STRANICA}/**`, async (route) => {
    const put = decodeURIComponent(new URL(route.request().url()).pathname.replace(`/${STRANICA}/`, "")) || "index.html";
    const gotovoe = vydumannye.get(put);
    const fajl = path.join(sajt, put);
    if (gotovoe === undefined && !existsSync(fajl)) return route.fulfill({ status: 404, body: "" });
    return route.fulfill({ status: 200, contentType: TIPY[path.extname(put)] ?? "application/octet-stream", body: gotovoe ?? readFileSync(fajl) });
  });
  await page.goto(`${BASE}/${STRANICA}/?o=${o.key ?? KEY}#list/${o.list ?? 1}`);
  await expect(page.locator("#num")).toContainText("/");
}

async function kadr(page: Page, imya: string) {
  if (!KADRY) return;
  await page.waitForTimeout(500);                             // картинки и рамка дорисовались
  await page.screenshot({ path: path.join(KADRY, `${imya}.png`) });
}

async function obvesti(page: Page, x0: number, y0: number, x1: number, y1: number) {
  const b = (await page.locator("#dbox .stage .sloj").boundingBox())!;
  await page.mouse.move(b.x + b.width * x0, b.y + b.height * y0);
  await page.mouse.down();
  await page.mouse.move(b.x + b.width * x1, b.y + b.height * y1, { steps: 6 });
  await page.mouse.up();
}

const knopka = (page: Page, name: string | RegExp) => page.getByRole("button", { name, exact: typeof name === "string" });

async function prinyat(page: Page) {
  await expect(page.getByText("Нейросеть дорабатывает…")).toBeVisible();
  await expect(knopka(page, "Отменить запрос")).toBeVisible();
}

async function vydelit(page: Page, tekst: string) {
  await knopka(page, "Доработать").click();
  await obvesti(page, 0.02, 0.02, 0.55, 0.65);
  await page.locator("#chto").fill(tekst);
}

const EKRANY = [
  { imya: "pk", viewport: { width: 1280, height: 800 }, hasTouch: false, isMobile: false },
  { imya: "tel", viewport: { width: 375, height: 667 }, hasTouch: true, isMobile: true },
] as const;

for (const e of EKRANY) {
  test.describe(`«Доработать» на настоящих ручках, ${e.imya}`, () => {
    test.use({ viewport: e.viewport, hasTouch: e.hasTouch, isMobile: e.isMobile });
    test.setTimeout(150_000);
    const errors: string[] = [];
    test.beforeEach(({ page }) => { errors.length = 0; page.on("pageerror", (x) => errors.push(String(x))); });
    test.afterEach(() => expect(errors).toEqual([]));

    test("чужой ключ — кнопки нет", async ({ page }) => {
      const otvety: number[] = [];
      page.on("response", (r) => { if (r.url().includes("/api/etazhi/")) otvety.push(r.status()); });
      await otkryt(page, { key: "n".repeat(40) });
      await expect.poll(() => otvety).toEqual([404]);
      await expect(page.locator("#dorab, #dbox, #bIst")).toHaveCount(0);
      await kadr(page, `${e.imya}-00-bez-prava`);
    });

    test("выделить → ждать → идёт → готово на другом листе → «было | стало» → оставить → перезагрузка → вернуть", async ({ page, request }) => {
      await otkryt(page);
      await expect(knopka(page, "Доработать")).toBeEnabled();
      await kadr(page, `${e.imya}-01-knopka`);
      await knopka(page, "Доработать").click();
      await expect(knopka(page, "Отправить")).toBeDisabled();
      await kadr(page, `${e.imya}-02-vybor-pusto`);
      await obvesti(page, 0.02, 0.02, 0.55, 0.65);
      await page.locator("#chto").fill("Убери лишнюю перегородку, комната — кабинет");
      await kadr(page, `${e.imya}-03-vybor`);
      await knopka(page, "Отправить").click();
      await prinyat(page);
      await expect(page.locator("#znak")).toHaveText("дорабатывается");
      expect(await poslednee(request, ODIN)).toMatchObject({ status: "queued", baza: 1, tekst: "Убери лишнюю перегородку, комната — кабинет" });
      await kadr(page, `${e.imya}-04-zhdem`);

      const z = await vzyat(request);                           // воркер взял — «идёт», на странице тот же ход
      expect(z.oblast).not.toBe("ves_plan");
      await knopka(page, /Следующий лист/).click();
      await expect(page.locator("#name")).toHaveText(DVA);
      await expect(page.locator("#prev")).toHaveAttribute("data-znak", "zhdem");
      expect((await otvetit(request, z, 2)).status()).toBe(200);
      await expect(page.locator("#vsp")).toHaveText("Лист 1: готово · открыть", { timeout: 15_000 });
      await expect(page.locator("#prev")).toHaveAttribute("data-znak", "srav");
      await kadr(page, `${e.imya}-05-gotovo-na-drugom`);
      await page.locator("#vsp").click();

      await expect(knopka(page, "Оставить")).toBeVisible();
      await expect(page.locator(".para .stalo img")).toBeVisible();
      await kadr(page, `${e.imya}-06-stalo`);
      await knopka(page, `Изменено вне рамки: ${ITOG.izmeneniya!.filter((i) => !i.v_ramke).length} · показать`).click();
      await expect(page.locator(".kolco").first()).toBeVisible();
      await kadr(page, `${e.imya}-07-vne-ramki`);
      if (e.imya === "tel") {
        await knopka(page, "Было").click();
        await expect(page.locator(".para")).toHaveAttribute("data-vid", "bylo");
        await kadr(page, `${e.imya}-08-bylo`);
      }
      await page.reload();                                      // нерешённый итог живёт на сервере
      await expect(knopka(page, "Оставить")).toBeVisible();
      await knopka(page, "Оставить").click();
      await expect(knopka(page, /История/)).toBeVisible();
      await expect(page.locator("#planbody img").first()).toHaveAttribute("src", /^data:image\/svg/);
      await expect(page.locator("#dbox")).toBeHidden();
      expect((await lista(request, ODIN)).tekushaya).toBe(2);
      await kadr(page, `${e.imya}-09-ostavleno`);
      await knopka(page, "3D").click();
      await expect(page.locator("#planbody iframe")).toHaveAttribute("src", /#plan=/);
      await knopka(page, "2D").click();

      await page.reload();
      await expect(page.locator("#planbody img").first()).toHaveAttribute("src", /^data:image\/svg/);
      await knopka(page, /История/).click();
      await expect(page.locator("#ist")).toContainText("Сейчас версия 2");
      await expect(page.locator("#ist")).toContainText("владелец");
      await kadr(page, `${e.imya}-10-istoriya`);
      await knopka(page, "Вернуть эту").click();
      await expect(page.locator("#ist")).toContainText("Сейчас версия 1");
      await expect(page.locator("#planbody img").first()).not.toHaveAttribute("src", /^data:/);
      expect((await lista(request, ODIN)).tekushaya).toBe(1);
    });

    test("отмена в очереди и во время чтения, сбой с «Ещё раз», «доработать ещё», пометки в истории", async ({ page, request }) => {
      await otkryt(page);
      await vydelit(page, "Поправь комнату");
      await knopka(page, "Отправить").click();
      await prinyat(page);
      await knopka(page, "Отменить запрос").click();            // ждал в очереди
      await expect(page.locator("#chto")).toHaveValue("Поправь комнату");
      await expect(page.locator("#plashka")).toHaveText("рамка: часть плана");
      expect(await poslednee(request, ODIN)).toMatchObject({ status: "cancelled" });

      await knopka(page, "Отправить").click();
      await prinyat(page);
      const chitaet = await vzyat(request);                     // уже читает
      await knopka(page, "Отменить запрос").click();
      await expect(page.locator("#chto")).toHaveValue("Поправь комнату");
      expect((await otvetit(request, chitaet, 2)).status()).toBe(409);       // поздний ответ отброшен
      expect(await poslednee(request, ODIN)).toMatchObject({ status: "cancelled" });

      await knopka(page, "Отправить").click();
      await prinyat(page);
      await vorker(request, null);
      await expect(page.getByText("Не получилось доработать")).toBeVisible({ timeout: 15_000 });
      await kadr(page, `${e.imya}-11-sboj`);
      const bylo = await poslednee(request, ODIN);
      await knopka(page, "Ещё раз").click();
      await prinyat(page);
      const snova = await poslednee(request, ODIN);
      expect(snova.id).not.toBe(bylo.id);
      expect(snova).toMatchObject({ tekst: bylo.tekst, status: "queued" });

      await vorker(request, 2);
      await expect(knopka(page, "Доработать ещё")).toBeVisible({ timeout: 15_000 });
      await knopka(page, "Доработать ещё").click();
      await expect(page.locator("#chto")).toHaveValue("");
      expect(await poslednee(request, ODIN)).toMatchObject({ reshenie: "ostavleno", pered_novoj: true });
      await kadr(page, `${e.imya}-12-dorabotat-eshche`);
      await obvesti(page, 0.4, 0.4, 0.9, 0.9);
      await page.locator("#chto").fill("И окно уже");
      await knopka(page, "Отправить").click();
      await prinyat(page);
      expect(await poslednee(request, ODIN)).toMatchObject({ baza: 2 });
      await vorker(request, 3);
      await knopka(page, "Отменить").click({ timeout: 15_000 });
      await expect(page.locator("#dbox")).toBeHidden();
      await knopka(page, /История/).click();
      for (const t of ["Сейчас версия 2", "оставлено перед новой доработкой", "отменено", "не получилось"]) await expect(page.locator("#ist")).toContainText(t);
      await kadr(page, `${e.imya}-13-istoriya-pometki`);
    });

    test("лист уже дорабатывается: другая вкладка опередила; сменила версию, пока выделяли", async ({ page, request }) => {
      await otkryt(page);
      await vydelit(page, "Моя правка");
      await izDrugojVkladki(request, ODIN);
      await knopka(page, "Отправить").click();
      await expect(page.getByText("Этот лист уже дорабатывается")).toBeVisible();
      await expect(knopka(page, "Отменить запрос")).toHaveCount(0);
      await kadr(page, `${e.imya}-14-uzhe-dorabatyvaetsya`);
      expect((await lista(request, ODIN)).istoriya).toHaveLength(1);

      await knopka(page, /Следующий лист/).click();
      await expect(page.locator("#name")).toHaveText(DVA);
      await vydelit(page, "Правка второго листа");
      const chuzhoe = await izDrugojVkladki(request, DVA);
      await vorker(request, 2);                                 // первым в очереди — лист один
      await vorker(request, 2);
      expect((await request.post(`${API}/reshenie?o=${KEY}`, { data: { id: chuzhoe, delo: "ostavit" } })).status()).toBe(200);
      await knopka(page, "Отправить").click();
      await expect(page.locator("#vsp")).toHaveText("Лист изменился — выделите область заново");
      await expect(page.locator("#chto")).toHaveValue("Правка второго листа");
      await expect(page.locator("#plashka")).toHaveText("рамка: не выделена");
      await kadr(page, `${e.imya}-15-list-izmenilsya`);
      expect((await lista(request, DVA)).istoriya).toHaveLength(1);
    });

    test("не дождались в срок — «не получилось», лист снова свободен", async ({ page, request }) => {
      posadit(1, ODIN, "queued", CFG.zhdat_max_s / 60 + 1, null);
      await otkryt(page);
      await expect(page.getByText("Не получилось доработать")).toBeVisible();
      await kadr(page, `${e.imya}-16-srok`);
      expect(await poslednee(request, ODIN)).toMatchObject({ status: "failed" });
      await knopka(page, "Ещё раз").click();
      await prinyat(page);
    });

    test("суточный потолок: кнопка неактивна и сказано почему", async ({ page }) => {
      posadit(CFG.sutki_max, "drugoj-list", "failed", 120, "otmeneno");
      await otkryt(page);
      await expect(page.locator("#limit")).toHaveText("На сегодня доработок больше нет, попробуйте завтра");
      await expect(knopka(page, "Доработать")).toBeDisabled();
      await kadr(page, `${e.imya}-17-limit`);
    });

    test("два этажа: выбранный план уходит в запрос", async ({ page, request }) => {
      await otkryt(page, { list: 2 });
      await knopka(page, "Доработать").click();
      await knopka(page, "Этаж 2").click();
      await knopka(page, "Весь план").click();
      await page.locator("#chto").fill("Мансарда — детская");
      await kadr(page, `${e.imya}-18-dva-etazha`);
      await knopka(page, "Отправить").click();
      await prinyat(page);
      expect(await poslednee(request, DVA)).toMatchObject({ uroven: "L2", oblast: "ves_plan" });
    });
  });
}
