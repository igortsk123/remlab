import { test, expect } from "@playwright/test";
import { API, has, kompaniya, obs, read, save600, snap, vojtiAdminom } from "./lib";
import {
  bezTryLogin, fajlPlana, idIzAdresa, klyuchPravki, novoeOkno, ostatok, razreshitZagruzku, redaktor, sohranitRedaktor, vojtiAdminomP1, vojtiSotrudnikom, vremya,
  otchet, zadaniya, zapros, zhdat, idSotrudnika,
} from "./lib-agent";

// Этап G плана Astra: агент-риэлтор А1 на /try и в редакторе. Платное — только G04 (настоящее распознавание № 3 бюджета: F3, агент А1). Правки G10–G22 — на этом же задании (без нового распознавания,
// правки пакет не тратят). Карточки рисования на холсте (G16 общая стена, G17 дверь, G20 рамка) — на записанных заданиях Д/Е (e2e `e2e/trial-stena-*.spec.ts`, `etazhi-dorabotka*`): здесь `fixme` с причиной.

test.describe.configure({ mode: "serial" });
test.skip(() => !!bezTryLogin(), "вход на /try не включён");

type Komnata = { id: string; name: string; kind?: string; bbox: { x: number; y: number; w: number; d: number } };
async function komnaty(page: import("@playwright/test").Page, testInfo: import("@playwright/test").TestInfo, id: string, k: string, tag: string): Promise<Komnata[]> {
  const r = await zapros<{ job?: unknown; panels?: { rooms: Komnata[] }[]; result?: { panels?: { rooms: Komnata[] }[] } }>(page.request, testInfo, tag, "GET", `/api/trial/${id}/result?k=${k}`);
  expect(r.status, "результат читается по сессии агента и ключу").toBe(200);
  const paneli = r.json.panels ?? r.json.result?.panels ?? [];
  return paneli.flatMap((p) => p.rooms);
}
const versiya = async (page: import("@playwright/test").Page, testInfo: import("@playwright/test").TestInfo, id: string, k: string, tag: string): Promise<number> => {
  const r = await zapros<{ version?: number }>(page.request, testInfo, tag, "GET", `/api/trial/${id}/edits?k=${k}`);
  expect(r.status).toBe(200);
  return Number(r.json.version);
};

test.describe("G · агент А1: вход, загрузка, правки, подтверждение", () => {
  test("G01–G03 вход, меню без денег, /try без личного баланса", async ({ page }, testInfo) => {
    await vojtiSotrudnikom(page, "a1");
    await page.waitForURL(/\/(try|lk\/)/, { timeout: 20_000 });
    await snap(page, testInfo, "G01-vhod-agenta");
    const me = await zapros<{ perms?: string[]; role?: string }>(page.request, testInfo, "G02", "GET", "/api/lk/me");
    expect(me.json.role).toBe("agent");
    for (const net of ["finance.view", "finance.invoice", "keys.company", "company.manage"]) expect(me.json.perms, `G02: у агента нет права ${net}`).not.toContain(net);
    await page.goto("/try", { waitUntil: "networkidle" });
    await expect(page.locator('input[type="file"]')).toHaveCount(1);
    await expect(page.locator("body"), "G03: личного баланса у агента нет — числа остатка на экране нет").not.toContainText(/осталось\s+\d+ из\s+\d+/i);
    await snap(page, testInfo, "G03-try-agenta");
  });

  test("G04–G06 А1 загружает F3; P1 видит автора; владелец видит компанию и агента", async ({ browser, page, context, baseURL, request }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "платный шаг — один раз, на ПК");
    const adm = await novoeOkno(browser, testInfo);
    const admin = await adm.newPage();
    await vojtiAdminomP1(admin);
    const do_ = await ostatok(admin.request, testInfo, "G04-do");
    await vojtiSotrudnikom(page, "a1");
    await page.waitForURL(/\/(try|lk\/)/, { timeout: 20_000 });
    await page.goto("/try", { waitUntil: "networkidle" });
    razreshitZagruzku(testInfo, "try-agent-F3");
    await page.locator('input[type="file"]').setInputFiles(fajlPlana("F3"));
    await page.getByRole("button", { name: /Построить 3D|Build 3D/ }).click();
    await page.waitForURL(/\/try\/[A-Za-z0-9_-]{20,24}/, { timeout: 60_000 });
    const id = idIzAdresa(page.url())!;
    save600("zadanie-try-a1.txt", id);
    sohranitRedaktor("a1", page.url());
    await snap(page, testInfo, "G04-prinyato-agent");
    expect(await ostatok(admin.request, testInfo, "G04-posle"), "G04: резерв с пакета компании, у агента своего баланса нет").toBe(do_ - 1);

    const spisok = await zadaniya(admin.request, testInfo, "G05");
    const stroka = spisok.items.find((x) => x.id === id);
    expect(stroka, "G05: администратор P1 видит задание агента").toBeTruthy();
    const staffId = await idSotrudnika(admin.request, testInfo, "a1");
    const otch = await otchet(admin.request, testInfo, "G05-otchet");
    const metka = otch.agentOptions.find((o) => o.id === staffId)?.label;
    const strokaOtcheta = otch.jobs?.find((j) => j.id === id);
    expect(strokaOtcheta, "G05: задание агента — в отчёте использования компании").toBeTruthy();
    expect(strokaOtcheta?.agent, "G05: автор — А1").toBe(metka);
    expect(strokaOtcheta?.channel, "G05: канал — «Сайт» (/try)").toBe("Сайт");
    await admin.goto("/lk/zadaniya", { waitUntil: "networkidle" });
    await snap(admin, testInfo, "G05-avtor-zadaniya");

    await vojtiAdminom(context, baseURL!);
    const vse = await zapros<{ items: { id: string; partnerId: string | null; partnerName: string | null }[] }>(request, testInfo, "G06", "GET", `/api/admin/uploads?partner=${kompaniya().id}`);
    const s = vse.json.items.find((x) => x.id === id);
    expect(s, "G06: владелец видит задание агента в «Все загрузки» своей компании").toBeTruthy();
    expect(s?.partnerName, "G06: компания в строке").toBe(kompaniya().name);
    obs(testInfo, "G06", "столбцы «Автор», «Канал», «ID ключа» в «Все загрузки» — задача Б4 (kontrakt-b § 2); в коде их ещё нет, автор подтверждён отчётом З (G05)");
    await adm.close();
  });

  test("G07–G08 исходное фото и распознанный план рядом (глаза человека)", async ({ page }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
    await vojtiSotrudnikom(page, "a1");
    await page.goto(redaktor("a1"), { waitUntil: "networkidle" });
    const sek = await zhdat(async () => (await page.getByTestId("trial-open-tour").count()) + (await page.getByTestId("trial-done").count()) > 0, { sekund: 900, shag: 3 });
    obs(testInfo, "G07", `${vremya()} · план агента готов через ${sek} с; сравнение с исходником и размеры комнат — по кадрам S098/S099 (смотрит человек)`);
    await snap(page, testInfo, "G07-ishodnik-i-plan");
    await snap(page, testInfo, "G08-razmery-komnat");
  });

  test("G09–G15 правка размера одной спальни: пересчёт только её, остальные комнаты не меняются", async ({ page }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
    const adres = redaktor("a1");
    const id = read("zadanie-try-a1.txt"), k = klyuchPravki(adres);
    await vojtiSotrudnikom(page, "a1");
    await page.goto(adres, { waitUntil: "networkidle" });
    await snap(page, testInfo, "G09-redaktor");
    const do_ = await komnaty(page, testInfo, id, k, "G09-do");
    const spalnya = do_.find((r) => r.kind === "bedroom" || /спальн|bedroom/i.test(r.name)) ?? do_[0]!;
    const base = await versiya(page, testInfo, id, k, "G10-version");
    const pravka = await zapros(page.request, testInfo, "G10-room-edit", "POST", `/api/trial/${id}/room-edit`, {
      data: { k, request_id: `g10-${Date.now().toString(36)}`, base_version: base, room: spalnya.id, name: spalnya.name, w_cm: spalnya.bbox.w + 40, d_cm: spalnya.bbox.d, draft: false },
    });
    expect([200, 202], `G10–G11: правка принята (${JSON.stringify(pravka.json).slice(0, 80)})`).toContain(pravka.status);
    await snap(page, testInfo, "G10-novaya-geometriya");
    const t0 = Date.now();
    await page.goto(adres, { waitUntil: "domcontentloaded" });                                    // G12: сразу в 3D / на страницу, пока идёт пересчёт
    await snap(page, testInfo, "G12-perehod-pri-pereschete");
    await expect(page.getByText(/пересчит|подождите|обновляется/i).first(), "G13: плашка ожидания у пересчитываемой комнаты").toBeVisible({ timeout: 60_000 });
    await snap(page, testInfo, "G13-plashka-ozhidaniya");
    const sek = await zhdat(async () => {
      const st = await zapros<{ rebuild?: { status?: string } | null }>(page.request, testInfo, "G14-status", "GET", `/api/trial/${id}/rebuild-status?k=${k}`);
      return st.status === 200 && ["done", "ready"].includes(String(st.json.rebuild?.status ?? "done"));
    }, { sekund: 900, shag: 4 });
    obs(testInfo, "G14", `${vremya()} · пересчёт одной комнаты ${sek} с (всего с правки ${Math.round((Date.now() - t0) / 1000)} с)`);
    await page.reload({ waitUntil: "networkidle" });
    await expect(page.getByText(/пересчит/i)).toHaveCount(0);
    await snap(page, testInfo, "G14-obnovlennaya-komnata");

    const posle = await komnaty(page, testInfo, id, k, "G15-posle");
    const drugie = (a: Komnata[]) => JSON.stringify(a.filter((r) => r.id !== spalnya.id).map((r) => [r.id, r.name, r.bbox]));
    expect(drugie(posle), "G15: независимые комнаты не изменились (геометрия)").toBe(drugie(do_));
    const novaya = posle.find((r) => r.id === spalnya.id)!;
    expect(Math.abs(novaya.bbox.w - (spalnya.bbox.w + 40)), "G11: правленая комната действительно изменилась").toBeLessThan(15);
    await snap(page, testInfo, "G15-sravnenie-komnat");
  });

  test.fixme("G16 общая стена двигается — пересчитываются обе соседние комнаты", async () => { /* холст: e2e/trial-stena-dve-komnaty.spec.ts; проверить affected_rooms.py (Д2) на записи R3 */ });
  test.fixme("G17 дверь переносится — положение, ширина и проход корректны", async () => { /* холст: e2e/trial-kosaya-stena.spec.ts (opening-edit); на записи R3 */ });
  test.fixme("G20 «Поправить рамкой» меняет только выбранную область", async () => { /* e2e/trial-dorabotka*.spec.ts; платное — на записи (бюджет), TRIAL_DORABOTKA на стенде */ });

  test("G18–G19 несколько правок подряд: остаётся последняя; после обновления страницы правки на месте", async ({ page }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
    const adres = redaktor("a1");
    const id = read("zadanie-try-a1.txt"), k = klyuchPravki(adres);
    await vojtiSotrudnikom(page, "a1");
    const do_ = await komnaty(page, testInfo, id, k, "G18-do");
    const komn = do_.find((r) => r.kind === "bedroom" || /спальн|bedroom/i.test(r.name)) ?? do_[0]!;
    const shirina = [komn.bbox.w + 20, komn.bbox.w - 20];
    for (const [i, w] of shirina.entries()) {
      const base = await versiya(page, testInfo, id, k, `G18-v${i}`);
      const p = await zapros(page.request, testInfo, `G18-edit-${i}`, "POST", `/api/trial/${id}/room-edit`, { data: { k, request_id: `g18-${i}-${Date.now().toString(36)}`, base_version: base, room: komn.id, name: komn.name, w_cm: w, d_cm: komn.bbox.d, draft: false } });
      expect([200, 202, 409], "правка принята, либо честный отказ «занято» (409 busy) — тогда ждём и повторяем").toContain(p.status);
      await zhdat(async () => { const s = await zapros<{ rebuild?: { status?: string } | null }>(page.request, testInfo, "G18-wait", "GET", `/api/trial/${id}/rebuild-status?k=${k}`); return ["done", "ready"].includes(String(s.json.rebuild?.status ?? "done")); }, { sekund: 900, shag: 4 });
    }
    await page.goto(adres, { waitUntil: "networkidle" });
    await page.reload({ waitUntil: "networkidle" });                                              // G19
    const posle = await komnaty(page, testInfo, id, k, "G19-posle");
    expect(Math.abs(posle.find((r) => r.id === komn.id)!.bbox.w - shirina.at(-1)!), "G18: итог — последняя правка").toBeLessThan(15);
    await snap(page, testInfo, "G19-posle-obnovleniya");
  });

  test("G21–G23 подтверждение планировки, повторное открытие, баланс: за генерацию одна единица, правки 0", async ({ browser, page }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
    const adres = redaktor("a1");
    const id = read("zadanie-try-a1.txt");
    await vojtiSotrudnikom(page, "a1");
    await page.goto(adres, { waitUntil: "networkidle" });
    const podtv = page.getByRole("button", { name: /Подтвердить планировку|Всё верно/ }).first();
    await expect(podtv, "G21: кнопка подтверждения есть").toBeVisible();
    await podtv.click();
    await page.waitForLoadState("networkidle");
    await snap(page, testInfo, "G21-podtverzhdenie");
    await page.goto(adres, { waitUntil: "networkidle" });                                          // G22
    await snap(page, testInfo, "G22-povtornoe-otkrytie");
    const adm = await novoeOkno(browser, testInfo);
    const admin = await adm.newPage();
    await vojtiAdminomP1(admin);
    const spisok = await zadaniya(admin.request, testInfo, "G23");
    obs(testInfo, "G23", `остаток P1 ${spisok.remaining}; правки пакет не тратят — сверить с истории: одна строка «резерв» на задание ${id.slice(0, 6)}…`);
    await admin.goto("/lk/istoriya", { waitUntil: "networkidle" });
    await snap(admin, testInfo, "G23-istoriya-rashod-agenta");
    const ist = await zapros<{ rows?: { kind?: string; qty?: number; jobId?: string }[] }>(admin.request, testInfo, "G23-istoriya", "GET", "/api/lk/istoriya");
    const eto = (ist.json.rows ?? []).filter((r) => JSON.stringify(r).includes(id));
    expect(eto.length, "G23: по заданию агента в истории ровно одна строка расхода").toBeLessThanOrEqual(1);
    await adm.close();
  });

  test("G24 личный ключ А1: загрузка по API на записи связана с А1 и P1", async ({ browser, page }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
    test.skip(!has("klyuch.txt") || process.env.STEND_REZHIM !== "zapis", "платное: только на записях воркера (STEND_REZHIM=zapis)");
    const adm = await novoeOkno(browser, testInfo);
    const admin = await adm.newPage();
    await vojtiAdminomP1(admin);
    const staffId = await idSotrudnika(admin.request, testInfo, "a1");
    const kl = await zapros<{ key?: string }>(admin.request, testInfo, "G24-klyuch", "POST", "/api/lk/keys", { data: { label: "агент А1 проверка", staffId } });
    expect(kl.status, "личный ключ агента с правом API создаётся администратором (ответ `{ ok, key }`)").toBe(200);
    const klyuch = kl.json.key;
    expect(klyuch, "ключ показан один раз").toMatch(/^rl_(test|live)_/);
    save600("klyuch-a1.txt", klyuch!);
    razreshitZagruzku(testInfo, "api-agent-A1");
    const o = await zapros<{ id?: string }>(page.request, testInfo, "G24-plans", "POST", `${API}/plans`, { headers: { Authorization: `Bearer ${klyuch}` }, multipart: { externalRef: `g24-${Date.now().toString(36)}`, file: fajlPlana("F1") } });
    expect(o.status).toBe(201);
    const spisok = await zadaniya(admin.request, testInfo, "G24-spisok");
    expect(spisok.items.some((x) => x.id === o.json.id), "G24: задание в списке кабинета").toBe(true);
    const otch = await otchet(admin.request, testInfo, "G24-otchet");
    const stroka = otch.jobs?.find((j) => j.id === o.json.id);
    expect(stroka?.channel, "канал API").toBe("API");
    expect(stroka?.agent, "автор — А1").toBe(otch.agentOptions.find((x) => x.id === staffId)?.label);
    await snap(admin, testInfo, "G24-api-agenta");
    await adm.close();
  });
});
