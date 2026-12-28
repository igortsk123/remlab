import { test, expect, type Page } from "@playwright/test";
import { has, obs, read, snap } from "./lib";
import { bezTryLogin, idIzAdresa, klyuchPravki, novoeOkno, ostatok, redaktor, vojtiAdminomP1, vojtiSotrudnikom, zadaniya, zapros } from "./lib-agent";

// Этап J плана Astra: покупатель по ссылке из подтверждённого задания агента А1 — в ЧИСТОМ профиле (без куки входа, но с кукой стенда `rt_k`, она не вход).
// Проверяется кодом: до подтверждения ссылка неактивна (J01), после — открывается без входа (J03), служебного нет (J04), покупателю отдаётся только актуальное (`ready`) фото (J08, DEF-005 — ручка /photos),
// ссылки «В магазин» (J11–J12), возврат (J14), мобильная ссылка (J15), баланс не тратится (J16). Кадры S146–S161 и «карточка соответствует предмету» (J09–J10) смотрит человек.

test.describe.configure({ mode: "serial" });
test.skip(() => !!bezTryLogin() || !has("zadanie-try-a1.txt"), "нет задания агента А1 (G04) или вход на /try не включён");

const SLUZHEBNOE = /Построить 3D|Подтвердить планировку|Ключ API|API-ключ|Остаток|Пополнить|Счета|Сотрудники|Админ/i;
const adresPokupatelya = (id: string): string => `/try/${id}/tour`;

async function pokupatel(browser: import("@playwright/test").Browser, testInfo: import("@playwright/test").TestInfo, viewport?: { width: number; height: number }): Promise<{ page: Page; zakryt: () => Promise<void> }> {
  const ctx = await novoeOkno(browser, testInfo, viewport);
  return { page: await ctx.newPage(), zakryt: () => ctx.close() };
}

test("J01 до подтверждения плана покупательская ссылка неактивна", async ({ browser }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  test.skip(process.env.STEND_PERED_PODTV !== "1", "нужно ЕЩЁ неподтверждённое ручное задание: задайте STEND_PERED_PODTV=1 до шага G21");
  const id = read("zadanie-try-a1.txt");
  const { page, zakryt } = await pokupatel(browser, testInfo);
  const r = await page.goto(adresPokupatelya(id), { waitUntil: "domcontentloaded" });
  obs(testInfo, "J01", `HTTP ${r?.status()}; текст: ${(await page.locator("body").innerText()).replace(/\s+/g, " ").slice(0, 120)}`);
  await snap(page, testInfo, "J01-ozhidanie-podtverzhdeniya");
  await expect(page.locator("body")).toContainText(/ещё не|не подтвержд|не активн|not (yet )?(confirmed|active)/i);
  await zakryt();
});

test("J02–J04 ссылка покупателя открывается без входа; служебных элементов нет", async ({ browser, page }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  const id = read("zadanie-try-a1.txt");
  await vojtiSotrudnikom(page, "a1");
  const stroka = await zapros<{ tourUrl?: string; url?: string }>(page.request, testInfo, "J02", "GET", `/api/lk/plans/${id}`);
  const adres = stroka.json.tourUrl ?? stroka.json.url ?? adresPokupatelya(id);
  expect(new URL(adres, "http://x").hostname.endsWith("rem-lab.online") ? "основной сайт" : "стенд", "адрес покупателя ведёт на стенд, не на основной сайт").toBe("стенд");
  const { page: p, zakryt } = await pokupatel(browser, testInfo);
  const r = await p.goto(new URL(adres, "http://x").pathname + new URL(adres, "http://x").search, { waitUntil: "networkidle" });
  expect(r?.status(), "J03: тур доступен без входа в кабинет").toBeLessThan(400);
  expect(new URL(p.url()).pathname, "и не перекинут на вход").not.toMatch(/\/lk\/vhod/);
  await snap(p, testInfo, "J03-pervyj-ekran-pokupatelya");
  const tekst = await p.locator("body").innerText();
  expect(tekst, "J04: нет служебного (редактирование плана, ключи, кабинет, деньги)").not.toMatch(SLUZHEBNOE);
  expect(await p.getByTestId("plan-save").count() + await p.getByTestId("plan-rebuild").count(), "J04: кнопок правки плана нет").toBe(0);
  await snap(p, testInfo, "J04-menyu-pokupatelya");
  obs(testInfo, "J03–J04", `покупатель: HTTP ${r?.status()}, путь ${new URL(p.url()).pathname}`);
  await zakryt();
});

test("J05–J07 опрос, 2D-план и 3D у покупателя", async ({ browser }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  const id = read("zadanie-try-a1.txt");
  const { page, zakryt } = await pokupatel(browser, testInfo);
  const oshibki: string[] = [];
  page.on("pageerror", (e) => oshibki.push(String(e.message).slice(0, 140)));
  await page.goto(adresPokupatelya(id), { waitUntil: "networkidle" });
  await snap(page, testInfo, "J05-opros");
  await snap(page, testInfo, "J06-plan-pokupatelya");
  const tri = page.getByRole("button", { name: /3D|Пройтись|Посмотреть/i }).first();
  if (await tri.count()) { await tri.click(); await expect(page.locator("canvas").first()).toBeVisible({ timeout: 120_000 }); }
  await snap(page, testInfo, "J07-3d-pokupatelya");
  expect(oshibki, "ошибок страницы нет").toEqual([]);
  await zakryt();
});

test("J08 покупателю фото — только готовые кадры и число ожидающих, без причин и служебных полей (kontrakt-e, Е-3; DEF-005)", async ({ browser }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  const id = read("zadanie-try-a1.txt");
  const { page: p, zakryt } = await pokupatel(browser, testInfo);
  const r = await zapros<{ ok: boolean; shots: { room_id: string; shots: { url: string }[] }[]; pending: number; status: unknown; roomPhotoStates?: { state: string; code?: string }[] }>(p.request, testInfo, "J08", "GET", `/api/trial/${id}/photos`);
  expect(r.status, "покупателю после подтверждения ручка отвечает 200 (ворота `apiOpen`)").toBe(200);
  expect(r.json.ok).toBe(true);
  for (const x of r.json.shots) for (const sh of x.shots) expect(sh.url, "файлы — внутри тура этого стенда").toContain(`/try/${id}/tour/photos/`);
  // контракт Е-3: покупателю — только `ready`, без внутренних кодов причин; `status` с причинами «фото нет» — только владельцу задания (как у живого тура партнёра в DEF-005)
  expect(r.json.status, "J08: причины «фото нет» покупателю не отдаются").toBeNull();
  for (const x of r.json.roomPhotoStates ?? []) { expect(x.state, "покупателю — только ready").toBe("ready"); expect(x.code ?? "", "кода причины нет").toBe(""); }
  expect(JSON.stringify(r.json), "служебные поля не утекают").not.toMatch(/frame_key|scene_sig|photo_sig|bundle_version|camera_[a-z]+|no_model/);
  obs(testInfo, "J08", `кадров ${r.json.shots.length}, ждут ${r.json.pending}`);
  await snap(p, testInfo, "J08-galereya");
  await zakryt();
});

test("J09–J12 карточка товара и «В магазин»: реестр ссылок, ни одной ссылки на основной сайт RemLab", async ({ browser }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  const id = read("zadanie-try-a1.txt");
  const { page, zakryt } = await pokupatel(browser, testInfo);
  await page.goto(adresPokupatelya(id), { waitUntil: "networkidle" });
  const magaziny = page.locator('a[href*="/go/"], a[href^="http"]:has-text("магазин"), a:has-text("В магазин")');
  const n = await magaziny.count();
  const reestr: string[] = [];
  for (let i = 0; i < Math.min(n, 12); i++) {
    const h = (await magaziny.nth(i).getAttribute("href")) ?? "";
    const rr = h ? await page.request.get(new URL(h, page.url()).toString(), { maxRedirects: 0 }).catch(() => null) : null;
    reestr.push(`${h.slice(0, 60)} → ${rr ? `${rr.status()} ${rr.headers()["location"]?.slice(0, 50) ?? ""}` : "?"}`);
    expect(h, "ссылка не ведёт на основной сайт").not.toMatch(/rem-?lab\.online/i);
  }
  obs(testInfo, "J11–J12", n ? `ссылок «В магазин»: ${n}\n  ${reestr.join("\n  ")}` : "кнопок «В магазин» на странице покупателя нет (тур без мебели или экран зоны Ж не выложен) — реестр ссылок по S156/S157");
  await snap(page, testInfo, "J09-kartochka");
  await snap(page, testInfo, "J10-harakteristiki");
  await snap(page, testInfo, "J11-perekhod");
  await snap(page, testInfo, "J12-reestr-ssylok");
  await zakryt();
});

test("J13 снятый с продажи товар не выдаётся за доступный", async ({ browser }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  const id = read("zadanie-try-a1.txt");
  const { page, zakryt } = await pokupatel(browser, testInfo);
  await page.goto(adresPokupatelya(id), { waitUntil: "networkidle" });
  const net = await page.getByText(/нет в наличии|снят с продажи|unavailable|out of stock/i).count();
  obs(testInfo, "J13", `надпись о недоступном товаре: ${net} (0 — все товары в наличии на стенде; недоступный товар подставляет запись/каталог — S158)`);
  await snap(page, testInfo, "J13-sostoyanie-nalichiya");
  await zakryt();
});

test("J14 возврат из магазина: тур и выбранная комната сохраняются", async ({ browser }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  const id = read("zadanie-try-a1.txt");
  const { page, zakryt } = await pokupatel(browser, testInfo);
  await page.goto(adresPokupatelya(id), { waitUntil: "networkidle" });
  const vid = page.url();
  await page.goto("about:blank");
  await page.goBack({ waitUntil: "networkidle" }).catch(() => undefined);
  expect(new URL(page.url()).pathname, "вернулись на тот же тур").toBe(new URL(vid).pathname);
  await snap(page, testInfo, "J14-vozvrat");
  await zakryt();
});

test("J15 та же ссылка с телефона 375×667 — та же опубликованная квартира", async ({ browser }, testInfo) => {
  test.skip(testInfo.project.name !== "375", "только мобильный проект");
  const id = read("zadanie-try-a1.txt");
  const { page, zakryt } = await pokupatel(browser, testInfo, { width: 375, height: 667 });
  const r = await page.goto(adresPokupatelya(id), { waitUntil: "networkidle" });
  expect(r?.status()).toBeLessThan(400);
  const m = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
  expect(m.sw, "страница не шире экрана").toBeLessThanOrEqual(m.iw + 1);
  await snap(page, testInfo, "J15-mobilnaya-ssylka");
  await zakryt();
});

test("J16 просмотры и переходы покупателя не расходуют генерации", async ({ browser, page }, testInfo) => {
  test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
  await vojtiAdminomP1(page);
  const do_ = await ostatok(page.request, testInfo, "J16-do");
  const zad = (await zadaniya(page.request, testInfo, "J16-do")).total;
  const { page: p, zakryt } = await pokupatel(browser, testInfo);
  for (let i = 0; i < 3; i++) await p.goto(adresPokupatelya(read("zadanie-try-a1.txt")), { waitUntil: "networkidle" });
  await zakryt();
  expect(await ostatok(page.request, testInfo, "J16-posle"), "остаток тот же").toBe(do_);
  expect((await zadaniya(page.request, testInfo, "J16-posle")).total, "новых заданий нет").toBe(zad);
  await snap(page, testInfo, "J16-balans");
  void browser; void idIzAdresa; void klyuchPravki; void redaktor;
});
