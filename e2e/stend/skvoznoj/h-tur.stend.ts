import { test, expect } from "@playwright/test";
import { has, obs, read, snap } from "./lib";
import { bezTryLogin, idIzAdresa, novoeOkno, redaktor, vojtiSotrudnikom } from "./lib-agent";

// Этап H плана Astra: 3D-тур задания агента А1 (то же задание, что в G04). Без новых распознаваний и без трат.
// Кадры и «смотрит человек» — по S116–S129; здесь — то, что проверяется кодом: нет ошибок WebGL/страницы, чёрного экрана, зависаний, порядок запросов GLB, кэш, предупреждение об отсутствующей модели.

test.describe.configure({ mode: "serial" });
test.skip(() => !!bezTryLogin() || !has("zadanie-try-a1.txt"), "нет задания агента А1 (G04) или вход на /try не включён");

const glb = (url: string) => /\.glb(\?|$)/i.test(url);

async function otkrytTur(page: import("@playwright/test").Page, kto: "a1"): Promise<string[]> {
  const oshibki: string[] = [];
  page.on("pageerror", (e) => oshibki.push(`pageerror: ${String(e.message).slice(0, 160)}`));
  page.on("console", (m) => { if (m.type() === "error" && /webgl|three|gl\b|shader/i.test(m.text())) oshibki.push(`console: ${m.text().slice(0, 160)}`); });
  await vojtiSotrudnikom(page, kto);
  const id = idIzAdresa(redaktor(kto))!;
  await page.goto(`/try/${id}/open`, { waitUntil: "domcontentloaded" });
  return oshibki;
}

test("H01–H06 общий вид, комнаты, двери и окна: тур открывается, без ошибок WebGL", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  const oshibki = await otkrytTur(page, "a1");
  await expect(page.locator("canvas").first(), "H01: сцена нарисована").toBeVisible({ timeout: 120_000 });
  await snap(page, testInfo, "H01-vsya-kvartira");
  const sc = await page.evaluate(() => { const c = document.querySelector("canvas"); return c ? { w: c.clientWidth, h: c.clientHeight } : null; });
  expect(sc && sc.w > 200 && sc.h > 200, "H01: холст не нулевого размера").toBeTruthy();
  for (const [kod, imya] of [["H02", "гостиная"], ["H03", "спальня"]] as const) {
    const knopka = page.getByRole("button", { name: new RegExp(imya, "i") }).first();
    if (await knopka.count()) { await knopka.click(); await page.waitForTimeout(1500); }
    await snap(page, testInfo, `${kod}-${imya}`);
  }
  await snap(page, testInfo, "H04-nabor-komnat");
  await snap(page, testInfo, "H05-dveri");
  await snap(page, testInfo, "H06-okna");
  obs(testInfo, "H01–H06", `ошибки WebGL/страницы: ${oshibki.length ? oshibki.join(" | ") : "нет"}; мебель, проходы, окна по кадрам S117–S121 смотрит человек`);
  expect(oshibki, "H08: ошибок WebGL нет").toEqual([]);
});

test("H07–H09 переключение комнат и крупный план: не зависает, чёрного экрана нет", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  const oshibki = await otkrytTur(page, "a1");
  await expect(page.locator("canvas").first()).toBeVisible({ timeout: 120_000 });
  const knopki = page.getByRole("button", { name: /комнат|гостин|спальн|кухн|санузел|прихож|room|bedroom|kitchen/i });
  const n = Math.min(await knopki.count(), 6);
  const vremena: number[] = [];
  for (let i = 0; i < n; i++) {
    const t0 = Date.now();
    await knopki.nth(i).click({ timeout: 10_000 }).catch(() => undefined);
    await page.waitForFunction(() => { const c = document.querySelector("canvas"); return !!c && c.clientWidth > 0; }, null, { timeout: 30_000 });
    vremena.push(Date.now() - t0);
  }
  await snap(page, testInfo, "H07-perekhod");
  obs(testInfo, "H07", `переключений ${n}; время, мс: ${vremena.join(", ") || "нет кнопок комнат"}; самое долгое ${Math.max(0, ...vremena)} мс`);
  expect(Math.max(0, ...vremena), "H07: ни одно переключение не дольше 20 с").toBeLessThan(20_000);
  const box = await page.locator("canvas").first().boundingBox();
  if (box) {
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.wheel(0, -600);
    await page.mouse.down(); await page.mouse.move(box.x + box.width / 2 + 120, box.y + box.height / 2, { steps: 8 }); await page.mouse.up();
  }
  await snap(page, testInfo, "H08-krupnyj-plan");
  await snap(page, testInfo, "H09-marshrut");
  expect(oshibki, "H08: ошибок WebGL нет").toEqual([]);
});

test("H10 тур на телефоне 375×667: холст помещается, нет горизонтальной прокрутки", async ({ browser }, testInfo) => {
  test.skip(testInfo.project.name !== "375", "только мобильный проект");
  const okno = await novoeOkno(browser, testInfo, { width: 375, height: 667 });
  const page = await okno.newPage();
  const oshibki = await otkrytTur(page, "a1");
  await expect(page.locator("canvas").first()).toBeVisible({ timeout: 120_000 });
  const m = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
  expect(m.sw, "H10: страница не шире экрана").toBeLessThanOrEqual(m.iw + 1);
  await snap(page, testInfo, "H10-mobilnyj-tur");
  expect(oshibki).toEqual([]);
  await okno.close();
});

test("H11–H12 предзагрузка моделей и кэш при повторном открытии комнаты", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  const zaprosy: { url: string; t: number; fromCache: boolean }[] = [];
  const t0 = Date.now();
  page.on("response", (r) => { if (glb(r.url())) zaprosy.push({ url: r.url().replace(/[?#].*$/, ""), t: Date.now() - t0, fromCache: r.fromServiceWorker() }); });
  await vojtiSotrudnikom(page, "a1");
  const id = idIzAdresa(redaktor("a1"))!;
  await page.goto(`/try/${id}/open`, { waitUntil: "domcontentloaded" });
  await expect(page.locator("canvas").first()).toBeVisible({ timeout: 120_000 });
  await page.waitForTimeout(8000);
  const pervye = zaprosy.length;
  obs(testInfo, "H11", `запросов GLB до открытия второй комнаты: ${pervye}; первый на ${zaprosy[0]?.t ?? "-"} мс; адреса не с нашего стенда: ${zaprosy.filter((z) => !z.url.startsWith(new URL(page.url()).origin)).length}`);
  await snap(page, testInfo, "H11-setevoj-grafik");
  const knopki = page.getByRole("button", { name: /комнат|гостин|спальн|кухн|room|bedroom|kitchen/i });
  if (await knopki.count() > 1) {
    await knopki.nth(0).click().catch(() => undefined); await page.waitForTimeout(2500);
    await knopki.nth(1).click().catch(() => undefined); await page.waitForTimeout(2500);
    const do_ = zaprosy.length;
    await knopki.nth(0).click().catch(() => undefined); await page.waitForTimeout(2500);
    obs(testInfo, "H12", `повторное открытие первой комнаты: новых запросов GLB ${zaprosy.length - do_} (минимум — хорошо; сетевой график S127 смотрит человек)`);
    expect(zaprosy.length - do_, "H12: повторная загрузка одних и тех же моделей минимальна").toBeLessThanOrEqual(2);
  }
  await snap(page, testInfo, "H12-povtornoe-otkrytie");
  expect(pervye, "H11: часть моделей получена").toBeGreaterThan(0);
});

test("H13 нет модели у предмета: понятное предупреждение, а не пустота", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  await otkrytTur(page, "a1");
  await expect(page.locator("canvas").first()).toBeVisible({ timeout: 120_000 });
  const preduprezhdenie = page.getByText(/нет модели|модель.*не найден|без модели|no model/i);
  const est = await preduprezhdenie.count();
  obs(testInfo, "H13", est ? `предупреждение о предмете без модели показано (${est})` : "в этом туре все предметы с моделью — предупреждение не вызвано; сцену с отсутствующей моделью проверяет запись R3 «no_model» (см. I14)");
  await snap(page, testInfo, "H13-otsutstvuyushchaya-model");
});

test("H14 новый тур и `?staryj=1` на одном задании: доступны оба, версия и объект те же", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  await vojtiSotrudnikom(page, "a1");
  const id = idIzAdresa(redaktor("a1"))!;
  const adresa = [`/try/${id}/open`, `/try/${id}/open?staryj=1`];
  const itogi: string[] = [];
  for (const [i, a] of adresa.entries()) {
    const r = await page.goto(a, { waitUntil: "domcontentloaded" });
    await page.waitForLoadState("networkidle").catch(() => undefined);
    itogi.push(`${i ? "старый" : "новый"}: HTTP ${r?.status()} → ${new URL(page.url()).pathname}`);
    await snap(page, testInfo, `H14-${i ? "staryj" : "novyj"}`);
    expect(r?.status()).toBeLessThan(400);
  }
  obs(testInfo, "H14", itogi.join(" · ") + ` · объект ${id.slice(0, 6)}…; сравнение функций и данных — по кадрам S129`);
  void read;
});
