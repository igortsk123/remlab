// «Доработать» на странице этажей (план etazhi-dorabotka-01, Ф3; T-20261208-34): все состояния в браузере, ПК и телефон.
// Сервера и нейросети нет: страница — копия листалки, ручки — поддельные (`etazhi-dorabotka/fake.ts`), скрипт — настоящая сборка.
// Кадры: ETAZHI_KADRY=<папка>. На настоящей странице: ETAZHI_SITE=<копия сайта>, ETAZHI_ITOG=<итог.json>, ETAZHI_LIST=<имя листа>.

import { execFileSync } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, readFileSync } from "node:fs";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { sdelatFake } from "./etazhi-dorabotka/fake";
import { fajly, ITOG, LISTY } from "./etazhi-dorabotka/listy";

const ROOT = "https://etazhi.test/etazhi-proba/";
const KEY = "k".repeat(40);
const KADRY = process.env.ETAZHI_KADRY;
const SITE = process.env.ETAZHI_SITE;
const itog = process.env.ETAZHI_ITOG ? (JSON.parse(readFileSync(process.env.ETAZHI_ITOG, "utf8")) as typeof ITOG) : ITOG;
const TIPY: Record<string, string> = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".json": "application/json", ".svg": "image/svg+xml", ".webp": "image/webp", ".css": "text/css" };

let sobrano = "";
test.beforeAll(({}, info) => {
  if (SITE) { sobrano = SITE; return; }
  sobrano = path.join(info.project.outputDir, `etazhi-dorabotka-${info.workerIndex}`);
  mkdirSync(sobrano, { recursive: true });
  copyFileSync("e2e/etazhi-dorabotka/listalka.html", path.join(sobrano, "index.html"));
  execFileSync("node", ["tools/etazhi-stranica/sobrat.mjs", "--site", sobrano]);
});

async function otkryt(page: Page, o: { vyklyucheno?: boolean; bezKlyucha?: boolean; list?: number } = {}) {
  const fake = sdelatFake(itog);
  const vydumannye = SITE ? new Map<string, string>() : fajly();
  const zaprosy: string[] = [];
  await page.route("https://etazhi.test/**", async (route) => {
    const url = new URL(route.request().url());
    zaprosy.push(url.pathname);
    if (url.pathname.startsWith("/api/")) {
      if (o.vyklyucheno || url.searchParams.get("o") !== KEY) return route.fulfill({ status: 404, json: { ok: false } });
      const r = fake.otvetit({ method: route.request().method(), url, body: route.request().postDataJSON() });
      return route.fulfill({ status: r.status, json: r.json });
    }
    const put = decodeURIComponent(url.pathname.replace("/etazhi-proba/", "")) || "index.html";
    const gotovoe = vydumannye.get(put);
    const fajl = path.join(sobrano, put);
    if (gotovoe === undefined && !existsSync(fajl)) return route.fulfill({ status: 404, body: "" });
    return route.fulfill({ status: 200, contentType: TIPY[path.extname(put)] ?? "application/octet-stream", body: gotovoe ?? readFileSync(fajl) });
  });
  await page.goto(`${ROOT}${o.bezKlyucha ? "" : `?o=${KEY}`}#list/${o.list ?? 1}`);
  await expect(page.locator("#num")).toContainText("/");
  return { fake, zaprosy };
}

async function kadr(page: Page, imya: string) {
  if (!KADRY) return;
  await page.waitForTimeout(400);                             // картинки и рамка дорисовались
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

/** Сервер принял запрос: «Отменить запрос» появляется только после его ответа (сама надпись ожидания — раньше). */
async function prinyat(page: Page) {
  await expect(page.getByText("Нейросеть дорабатывает…")).toBeVisible();
  await expect(knopka(page, "Отменить запрос")).toBeVisible();
}

async function otpravit(page: Page, tekst: string) {
  await knopka(page, "Доработать").click();
  await obvesti(page, 0.02, 0.02, 0.55, 0.65);
  await page.locator("#chto").fill(tekst);
  await knopka(page, "Отправить").click();
}

const EKRANY = [
  { imya: "pk", viewport: { width: 1280, height: 800 }, hasTouch: false, isMobile: false },
  { imya: "tel", viewport: { width: 375, height: 667 }, hasTouch: true, isMobile: true },
] as const;

for (const e of EKRANY) {
  test.describe(`«Доработать», ${e.imya}`, () => {
    test.use({ viewport: e.viewport, hasTouch: e.hasTouch, isMobile: e.isMobile });
    test.setTimeout(120_000);
    const errors: string[] = [];
    test.beforeEach(({ page }) => { errors.length = 0; page.on("pageerror", (x) => errors.push(String(x))); });
    test.afterEach(() => expect(errors).toEqual([]));

    test("без ключа и при выключенных ручках страница как была", async ({ page }) => {
      const a = await otkryt(page, { bezKlyucha: true });
      await page.waitForTimeout(500);
      expect(a.zaprosy.filter((p) => p.endsWith("dorabotka.js"))).toEqual([]);
      await expect(page.locator("#dorab")).toHaveCount(0);
      await page.unrouteAll();
      const b = await otkryt(page, { vyklyucheno: true });
      await expect.poll(() => b.zaprosy.some((p) => p.startsWith("/api/"))).toBe(true);
      await page.waitForTimeout(500);
      await expect(page.locator("#dorab, #dbox, #bIst")).toHaveCount(0);
      await kadr(page, `${e.imya}-00-vyklyucheno`);
    });

    test("выделить → отправить → готово на другом листе → «было | стало» → оставить → история", async ({ page }) => {
      const list = SITE ? process.env.ETAZHI_LIST! : LISTY[0];
      const nomer = SITE ? Number(process.env.ETAZHI_NOMER ?? 1) : 1;
      const { fake } = await otkryt(page, { list: nomer });
      await expect(knopka(page, "Доработать")).toBeEnabled();
      await kadr(page, `${e.imya}-01-knopka`);

      await knopka(page, "Доработать").click();
      await expect(knopka(page, "Отправить")).toBeDisabled();
      await kadr(page, `${e.imya}-02-vybor-pusto`);
      await obvesti(page, 0.02, 0.02, 0.55, 0.65);
      await page.locator("#chto").fill("Убери лишнюю перегородку, комната — кабинет");
      await expect(page.locator("#plashka")).toHaveText("рамка: часть плана");
      await page.locator("#chto").press("ArrowRight");
      await expect(page.locator("#name")).toHaveText(list);
      await kadr(page, `${e.imya}-03-vybor`);

      await knopka(page, "Отправить").click();
      await prinyat(page);
      await expect(page.locator("#znak")).toHaveText("дорабатывается");
      expect(fake.prislano).toHaveLength(1);
      expect(fake.poslednee(list)).toMatchObject({ baza: 1, tekst: "Убери лишнюю перегородку, комната — кабинет" });
      expect(fake.poslednee(list).oblast).not.toBe("ves_plan");
      await kadr(page, `${e.imya}-04-zhdem`);

      await knopka(page, /Следующий лист/).click();
      await expect(page.locator("#name")).not.toHaveText(list);
      await expect(page.locator("#prev")).toHaveAttribute("data-znak", "zhdem");
      fake.gotovo(list);
      await expect(page.locator("#vsp")).toHaveText(`Лист ${nomer}: готово · открыть`, { timeout: 12_000 });
      await expect(page.locator("#prev")).toHaveAttribute("data-znak", "srav");
      await kadr(page, `${e.imya}-05-gotovo-na-drugom`);
      await page.locator("#vsp").click();

      await expect(knopka(page, "Оставить")).toBeVisible();
      await expect(page.locator(".para .stalo img")).toBeVisible();
      // «Было» рисуется тем же кодом, что «Стало» (метка — стили рисунка /try), а не картинкой страницы, собранной раньше
      if (itog.bylo) for (const pol of ["bylo", "stalo"]) await expect(page.locator(`.para .${pol} img`)).toHaveAttribute("src", /--color-bg-primary/);
      await kadr(page, `${e.imya}-06-stalo`);
      const vne = itog.izmeneniya!.filter((i) => !i.v_ramke).length;
      await knopka(page, `Изменено вне рамки: ${vne} · показать`).click();
      await expect(page.locator(".kolco").first()).toBeVisible();
      await kadr(page, `${e.imya}-07-vne-ramki`);
      if (e.imya === "pk") await expect(page.locator(".para .pol.bylo img")).toBeVisible();   // на ПК оба плана рядом, переключателя нет
      else {
        await knopka(page, "Было").click();
        await expect(page.locator(".para")).toHaveAttribute("data-vid", "bylo");
        await kadr(page, `${e.imya}-08-bylo`);
      }

      await knopka(page, "Оставить").click();
      await expect(knopka(page, /История/)).toBeVisible();
      await expect(page.locator("#planbody img").first()).toHaveAttribute("src", /^data:image\/svg/);
      await expect(page.locator("#dbox")).toBeHidden();
      await kadr(page, `${e.imya}-09-ostavleno`);
      await knopka(page, "3D").click();
      await expect(page.locator("#planbody iframe")).toHaveAttribute("src", /#plan=/);
      if (SITE) await page.waitForTimeout(6000);
      await kadr(page, `${e.imya}-10-ostavleno-3d`);
      await knopka(page, "2D").click();

      await page.reload();                                     // состояние — на сервере
      await expect(page.locator("#planbody img").first()).toHaveAttribute("src", /^data:image\/svg/);
      await knopka(page, /История/).click();
      await expect(page.locator("#ist")).toContainText("Сейчас версия 2");
      await kadr(page, `${e.imya}-11-istoriya`);
      await knopka(page, "Вернуть эту").click();
      await expect(page.locator("#ist")).toContainText("Сейчас версия 1");
      await expect(page.locator("#planbody img").first()).toHaveAttribute("src", /\.svg/);
      await expect(page.locator("#planbody img").first()).not.toHaveAttribute("src", /^data:/);
    });

    test("отмена, сбой с «Ещё раз», «доработать ещё», чужой запрос и дневной лимит", async ({ page }) => {
      const list = SITE ? process.env.ETAZHI_LIST! : LISTY[0];
      const nomer = SITE ? Number(process.env.ETAZHI_NOMER ?? 1) : 1;
      const { fake } = await otkryt(page, { list: nomer });

      await otpravit(page, "Поправь комнату");
      await knopka(page, "Отменить запрос").click();
      await expect(page.locator("#chto")).toHaveValue("Поправь комнату");
      await expect(page.locator("#plashka")).toHaveText("рамка: часть плана");
      expect(fake.poslednee(list).status).toBe("cancelled");

      await knopka(page, "Отправить").click();
      await prinyat(page);
      fake.sboj(list);
      await expect(page.getByText("Не получилось доработать")).toBeVisible({ timeout: 12_000 });
      await kadr(page, `${e.imya}-12-sboj`);
      const bylo = fake.poslednee(list);
      await knopka(page, "Ещё раз").click();
      await prinyat(page);
      expect(fake.poslednee(list).id).not.toBe(bylo.id);
      expect(fake.poslednee(list).tekst).toBe(bylo.tekst);

      fake.gotovo(list);
      await expect(knopka(page, "Доработать ещё")).toBeVisible({ timeout: 12_000 });
      const pervyj = fake.poslednee(list);
      await knopka(page, "Доработать ещё").click();
      await expect(page.locator("#chto")).toHaveValue("");
      expect(pervyj).toMatchObject({ reshenie: "ostavleno", pered_novoj: true });
      await kadr(page, `${e.imya}-13-dorabotat-eshche`);
      await obvesti(page, 0.4, 0.4, 0.9, 0.9);
      await page.locator("#chto").fill("И окно уже");
      await knopka(page, "Отправить").click();
      await prinyat(page);
      expect(fake.poslednee(list).baza).toBe(2);
      fake.gotovo(list);
      await knopka(page, "Отменить").click({ timeout: 12_000 });
      await expect(page.locator("#dbox")).toBeHidden();
      await knopka(page, /История/).click();
      await expect(page.locator("#ist")).toContainText("оставлено перед новой доработкой");
      await expect(page.locator("#ist")).toContainText("отменено");
      await expect(page.locator("#ist")).toContainText("не получилось");
      await kadr(page, `${e.imya}-14-istoriya-pometki`);
      await knopka(page, "Закрыть историю").click();

      fake.chuzhoj(list);
      await page.reload();
      await expect(page.getByText("Этот лист уже дорабатывается")).toBeVisible();
      await expect(knopka(page, "Отменить запрос")).toHaveCount(0);
      await kadr(page, `${e.imya}-15-chuzhoj`);

      fake.sboj(list);
      fake.ischerpat();
      await page.reload();
      await knopka(page, "Закрыть").click();
      await expect(knopka(page, "Доработать")).toBeDisabled();
      await expect(page.locator("#limit")).toHaveText("На сегодня доработок больше нет, попробуйте завтра");
      await kadr(page, `${e.imya}-16-limit`);
    });

    test("два этажа: выбранный план уходит в запрос", async ({ page }) => {
      test.skip(!!SITE, "выдуманный лист");
      const { fake } = await otkryt(page, { list: 2 });
      await knopka(page, "Доработать").click();
      await knopka(page, "Этаж 2").click();
      await knopka(page, "Весь план").click();
      await page.locator("#chto").fill("Мансарда — детская");
      await kadr(page, `${e.imya}-17-dva-etazha`);
      await knopka(page, "Отправить").click();
      await prinyat(page);
      expect(fake.poslednee(LISTY[1])).toMatchObject({ uroven: "L2", oblast: "ves_plan" });
    });
  });
}
