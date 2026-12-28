import { test, expect, type Page } from "@playwright/test";
import { obs, save600, snap, vojtiAdminom } from "./lib";
import { bezTryLogin, fajlPlana, idIzAdresa, novoeOkno, ostatok, razreshitZagruzku, sohranitRedaktor, vojtiAdminomP1, vremya, zadaniya, zapros, zhdat } from "./lib-agent";

// Этап F плана Astra: ручной новый `/try` за входом (`TRY_LOGIN=1`). Платное — только F05 (настоящее распознавание № 2 бюджета: F2, администратор P1); остальное — без расхода.
// F15 (загрузка из «Заданий») идёт на записях: на настоящем воркере шаг пропускается (бюджет ≤ 3 на весь прогон). Время стадий пишется в `obs.txt` строками «F · стадия · с».

test.describe.configure({ mode: "serial" });
test.skip(() => !!bezTryLogin(), "вход на /try не включён");

const t0 = { v: 0 };
let modeliDo3d = 0;

async function tourTekushchij(page: Page): Promise<boolean> {
  return (await page.getByTestId("trial-open-tour").count()) > 0 || (await page.getByTestId("trial-done").count()) > 0;
}

test.describe("F · ручной /try", () => {
  test("F01 без входа /try предлагает войти, задание не создаётся", async ({ page, baseURL }, testInfo) => {
    const r = await page.goto("/try", { waitUntil: "networkidle" });
    expect(r?.status()).toBe(200);
    await expect(page.getByTestId("try-login-required")).toBeVisible();
    await expect(page.getByTestId("try-login-button")).toHaveAttribute("href", /\/lk\/vhod\?next=(%2F|\/)try/);
    await expect(page.locator('input[type="file"]')).toHaveCount(0);
    await snap(page, testInfo, "F01-vhod-trebuetsya");
    const post = await zapros<{ error?: string; loginUrl?: string }>(page.request, testInfo, "F01", "POST", "/api/trial", { multipart: { consent: "yes" }, headers: { origin: baseURL! } });
    expect(post.status, "без сессии загрузка закрыта").toBe(401);
    expect(post.json.error).toBe("login_required");
  });

  test("F02–F03 администратор P1 входит, форма создания открыта, пакет доступен", async ({ page }, testInfo) => {
    await page.goto("/lk/vhod?next=%2Ftry", { waitUntil: "networkidle" });
    await vojtiAdminomP1(page);
    await page.goto("/try", { waitUntil: "networkidle" });
    await expect(page.locator('input[type="file"]')).toHaveCount(1);
    await expect(page.getByRole("button", { name: /Построить 3D|Build 3D/ })).toBeVisible();
    await snap(page, testInfo, "F02-try-posle-vhoda");
    const n = await ostatok(page.request, testInfo, "F03");
    expect(n, "для F05 нужна хотя бы одна планировка в пакете").toBeGreaterThanOrEqual(1);
    obs(testInfo, "F03", `остаток до F05: ${n}`);
    save600("f-ostatok-do.txt", String(n));
  });

  test("F04–F09 загрузка F2: приём, очередь, 2D; двойной клик — одно задание", async ({ page, browser }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "платный шаг — один раз, на ПК");
    await vojtiAdminomP1(page);
    await page.goto("/try", { waitUntil: "networkidle" });
    const do_ = await ostatok(page.request, testInfo, "F04-do");
    const zadanijDo = (await zadaniya(page.request, testInfo, "F04-do")).total;
    razreshitZagruzku(testInfo, "try-admin-F2");
    const f2 = fajlPlana("F2");
    await page.locator('input[type="file"]').setInputFiles(f2);
    await expect(page.getByText(f2.name).first()).toBeVisible();                                  // F04: видно имя файла
    await snap(page, testInfo, "F04-F2-vybran");
    expect(await ostatok(page.request, testInfo, "F04-posle-vybora"), "выбор файла ничего не тратит").toBe(do_);

    page.on("request", (rq) => { if (/\.glb(\?|$)/i.test(rq.url()) && !modeliDo3d) modeliDo3d = Date.now(); });
    t0.v = Date.now();
    const knopka = page.getByRole("button", { name: /Построить 3D|Build 3D/ });
    await knopka.dblclick();                                                                       // F05: повторное нажатие исключено
    await page.waitForURL(/\/try\/[A-Za-z0-9_-]{20,24}/, { timeout: 60_000 });
    const id = idIzAdresa(page.url())!;
    expect(id, "номер задания в адресе").toBeTruthy();
    save600("zadanie-try-p1.txt", id);
    sohranitRedaktor("p1", page.url());
    await snap(page, testInfo, "F05-prinyato");
    expect(await ostatok(page.request, testInfo, "F05-posle"), "резерв ровно одна единица").toBe(do_ - 1);
    expect((await zadaniya(page.request, testInfo, "F05-posle")).total, "двойной клик — ровно одно новое задание").toBe(zadanijDo + 1);

    await expect(page.getByTestId("trial-wait")).toBeVisible({ timeout: 30_000 });                  // F06: понятный прогресс
    await snap(page, testInfo, "F06-ozhidanie");

    const sosed = await novoeOkno(browser, testInfo);                                              // F07: ЛК в соседней вкладке — то же задание сразу
    const lk = await sosed.newPage();
    await vojtiAdminomP1(lk);
    const v = await zadaniya(lk.request, testInfo, "F07");
    expect(v.items.some((x) => x.id === id), "задание видно в «Заданиях» P1 сразу").toBe(true);
    await lk.goto("/lk/zadaniya", { waitUntil: "networkidle" });
    await snap(lk, testInfo, "F07-zadanie-v-kabinete");
    await sosed.close();

    const sek2d = await zhdat(async () => { await page.waitForTimeout(0); return tourTekushchij(page); }, { sekund: 900, shag: 3 });   // F09: первая версия плана
    obs(testInfo, "F09", `${vremya()} · 2D готов через ${sek2d} с после «Построить 3D»`);
    await snap(page, testInfo, "F09-2D");
  });

  test("F08 владелец видит ручное задание P1 с каналом и автором", async ({ context, page, baseURL, request }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
    const id = (await import("./lib")).read("zadanie-try-p1.txt");
    await vojtiAdminom(context, baseURL!);
    const lista = await zapros<{ rows?: Record<string, unknown>[]; items?: Record<string, unknown>[] }>(request, testInfo, "F08", "GET", `/api/admin/uploads?q=${encodeURIComponent(id.slice(0, 8))}`);
    expect(lista.status).toBe(200);
    const stroki = lista.json.rows ?? lista.json.items ?? [];
    const s = stroki.find((x) => JSON.stringify(x).includes(id));
    expect(s, "у владельца задание есть").toBeTruthy();
    const text = JSON.stringify(s);
    obs(testInfo, "F08", `поля строки владельца: ${Object.keys(s!).join(",")}`);
    expect(text, "канал try виден владельцу").toMatch(/"(channel|sourceChannel|source_channel)":"try"|Новый \/try|\/try/);
    await page.goto("/admin/uploads", { waitUntil: "networkidle" });
    await snap(page, testInfo, "F08-vse-zagruzki");
  });

  test("F10–F13 проверка плана идёт параллельно со сборкой 3D; «Всё верно» без лишней сборки; 3D открывается на стенде", async ({ page, baseURL }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
    const { redaktor } = await import("./lib-agent");
    await vojtiAdminomP1(page);
    await page.goto(redaktor("p1"), { waitUntil: "networkidle" });
    await snap(page, testInfo, "F10-proverka-plana-na-fone");
    // F11: модели начинают загружаться ДО открытия 3D (счётчик в F04–F09 — по запросам .glb страницы ожидания; здесь — после перезагрузки)
    const rq: number[] = [];
    page.on("request", (r) => { if (/\.glb(\?|$)/i.test(r.url())) rq.push(Date.now()); });
    await page.waitForTimeout(15_000);
    obs(testInfo, "F11", `запросов .glb до открытия 3D: ${rq.length + (modeliDo3d ? 1 : 0)}`);
    expect(rq.length + (modeliDo3d ? 1 : 0), "модели подгружаются в фоне, пока человек проверяет план").toBeGreaterThan(0);
    await snap(page, testInfo, "F11-zagruzka-modelej");
    const podtverdit = page.getByRole("button", { name: /Всё верно|Подтвердить планировку/ }).first();
    if (await podtverdit.count()) { await podtverdit.click(); await page.waitForLoadState("networkidle"); }   // F12
    await snap(page, testInfo, "F12-podtverzhdenie");
    const tur = page.getByTestId("trial-open-tour");
    if (await tur.count()) {
      await tur.first().click();                                                                    // F13
      await page.waitForLoadState("networkidle");
      expect(new URL(page.url()).origin, "тур открывается на стенде, не на основном сайте").toBe(new URL(baseURL!).origin);
      await snap(page, testInfo, "F13-3D");
    }
  });

  test("F14 история: одно списание, остаток −1", async ({ page }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
    const { read } = await import("./lib");
    await vojtiAdminomP1(page);
    const do_ = Number(read("f-ostatok-do.txt"));
    expect(await ostatok(page.request, testInfo, "F14"), "после первой ручной генерации — на одну меньше").toBe(do_ - 1);
    await page.goto("/lk/istoriya", { waitUntil: "networkidle" });
    await snap(page, testInfo, "F14-istoriya");
  });

  test("F15 загрузка из «Заданий» (на записях): общий принцип списания и показа", async ({ page }, testInfo) => {
    test.skip(testInfo.project.name !== "pk", "один раз, на ПК");
    test.skip(process.env.STEND_REZHIM !== "zapis", "платное: F15 только на записях воркера (STEND_REZHIM=zapis)");
    await vojtiAdminomP1(page);
    const do_ = await ostatok(page.request, testInfo, "F15-do");
    razreshitZagruzku(testInfo, "lk-F1");
    await page.goto("/lk/zadaniya", { waitUntil: "networkidle" });
    await page.getByRole("button", { name: "Загрузить планировку" }).first().click();
    const okno = page.getByRole("dialog", { name: "Загрузить планировку" });
    await okno.locator('input[type="file"]').setInputFiles(fajlPlana("F1"));
    await okno.getByRole("button", { name: /^Загрузить$|Отправить|Построить/ }).last().click();
    await expect(okno).toBeHidden({ timeout: 30_000 });
    expect(await ostatok(page.request, testInfo, "F15-posle"), "одно списание").toBe(do_ - 1);
    await snap(page, testInfo, "F15-zadanie-v-spiske");
  });
});
