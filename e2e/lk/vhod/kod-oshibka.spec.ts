import { test, expect, type Page, type TestInfo } from "@playwright/test";

// План Астры №852 (тип В, «Вход в Админ», состояние kod-oshibka = шаг «Код из Телеграма», введён неверный код).
// Независимая проверка: код экрана не трогаем. Состояния и подписи — из макета (maket-vse/sverka-en-dannye/izvlecheno.json, ключ vhod, kod / kod-oshibka).
//
// КАК ПОЛУЧЕНО СОСТОЯНИЕ. Настоящий «код в Телеграм» и настоящий админ нужны базе и боту, которых в тестовом приложении нет, а выдумывать данные в базе нельзя.
// Поэтому ответы ручки `/admin/enter` на шаги «запросить код» и «проверить код» подменяются в самом браузере (page.route): сервер отвечает «код ушёл» и «неверный код» (401, error "bad") —
// ровно как настоящий (`app/admin/enter/route.ts`, `lib/admin/login.ts`). В базу ничего не пишется, телефон — пример из самой формы, наружу он не уходит.
// Что идёт на НАСТОЯЩИЙ сервер без базы (права): чужой Origin, мусорное тело, неизвестное действие, старая ссылка GET — ответ приходит раньше, чем база нужна.
//
// РАСХОЖДЕНИЯ КОДА С МАКЕТОМ (найдены при замере на 6dd2e8d3c) — дословный текст макета проверяет test.fixme внизу файла, остальное проверено по смыслу:
//   заголовок «Введите код из Телеграма» (в макете «Код из Телеграма»), поле «Код из Телеграма или постоянный код» (в макете «Код»), «Открыть бота в Телеграме» (в макете «Открыть бота»),
//   «Неверный код. Проверьте код из бота или введите постоянный код.» (в макете — «…или введите постоянный.»).

// Как у остальных спек e2e/lk (общий CI берёт всю папку): без пары Админа (LK_E2E_ADMIN_PAIR) и без тестовой базы (TEST_DATABASE_URL, в CI она есть) файл пропускается; пропуск ≠ зелёный.
// Сам файл ни пару, ни базу не читает (ответы «Админа» подменены в браузере) — условие нужно только для единообразия с соседями.
test.skip(!process.env.LK_E2E_ADMIN_PAIR && !process.env.TEST_DATABASE_URL, "нет ни LK_E2E_ADMIN_PAIR=<телефон>:<6 цифр>, ни TEST_DATABASE_URL: пропуск ≠ зелёный");

const SHIRINY = [375, 768, 1600, 1920] as const;
/** Пример номера из самой формы и макета. Ответы сервера подменены — никуда не отправляется. */
const TEL = "+7 900 123-45-67";
const NEVERNYJ = /^Неверный код\./;

type Vyzov = { action?: string; phone?: string; code?: string; kind?: string };
type Otvet = { status: number; body: Record<string, unknown> };

/** Подменяет `/admin/enter`: «запросить код» — отвечает `zapros`, «проверить код» — `proverka`. Возвращает список вызовов, чтобы проверить, что именно ушло. */
async function podmenitServer(page: Page, o: { zapros?: Otvet; proverka?: Otvet } = {}): Promise<Vyzov[]> {
  const vyzovy: Vyzov[] = [];
  const zapros = o.zapros ?? { status: 200, body: { state: "sent" } };
  const proverka = o.proverka ?? { status: 401, body: { error: "bad" } };
  await page.route("**/admin/enter", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    const b = (route.request().postDataJSON() ?? {}) as Vyzov;
    vyzovy.push(b);
    const r = b.action === "request" ? zapros : proverka;
    await route.fulfill({ status: r.status, contentType: "application/json", headers: { "Cache-Control": "no-store" }, body: JSON.stringify(r.body) });
  });
  return vyzovy;
}

const pole = (page: Page) => page.getByLabel(/Код из Телеграма или постоянный код/);
// role=alert есть ещё у служебного объявителя маршрута Next.js (`__next-route-announcer__`), поэтому берём именно строку формы: <p role=alert>
const oshibka = (page: Page) => page.locator("p[role=alert]");
const vbok = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);

/** Форма → телефон → «Получить код в Телеграме» → шаг «Код из Телеграма». */
async function dojtiDoKoda(page: Page) {
  await page.goto("/admin/vhod", { waitUntil: "load" });
  await page.getByLabel("Телефон").fill(TEL);
  await page.getByRole("button", { name: "Получить код в Телеграме" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Введите код из Телеграма");
}

/** Шаг кода и неверный код: состояние kod-oshibka. */
async function kodOshibka(page: Page, kod = "123456") {
  await dojtiDoKoda(page);
  await pole(page).fill(kod);                       // 6-я цифра сама отправляет код, как и задумано формой
  await expect(oshibka(page)).toHaveText(NEVERNYJ);
}

/** Кадр в папку отчёта прогона (`test-results/…`) и во вложения теста. */
async function kadr(page: Page, testInfo: TestInfo, imya: string) {
  const path = testInfo.outputPath(`${imya}.png`);
  await page.waitForTimeout(600);                    // после ответа «Войти» ещё проявляется (переход) — снимаем, когда кнопка уже не бледная
  await page.screenshot({ path, fullPage: false });
  await testInfo.attach(imya, { path, contentType: "image/png" });
}

// ───────────────────────── действия состояния ─────────────────────────

test.describe("Вход в Админ · kod-oshibka · действия", () => {
  test("неверный код: на сервер уходит одна проверка «tg», красная строка «Неверный код.», поле подсвечено, «Войти» доступна, вход не выдан", async ({ page, context }) => {
    const vyzovy = await podmenitServer(page);
    await kodOshibka(page);
    const proverki = vyzovy.filter((v) => v.action === "verify");
    expect(proverki, "проверок кода ушло").toHaveLength(1);
    expect(proverki[0]).toMatchObject({ action: "verify", phone: TEL, code: "123456", kind: "tg" });
    await expect(pole(page)).toHaveAttribute("aria-invalid", "true");
    await expect(page.getByRole("button", { name: "Войти", exact: true })).toBeEnabled();
    expect(new URL(page.url()).pathname, "остались на форме входа").toBe("/admin/vhod");
    expect((await context.cookies()).some((c) => c.name === "lk_admin"), "cookie входа не выдана").toBe(false);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Введите код из Телеграма");
  });

  test("шаг кода открывается с курсором в поле кода — до всякого ввода", async ({ page }) => {
    await podmenitServer(page);
    await dojtiDoKoda(page);
    await expect(pole(page)).toBeFocused();
  });

  test("первый шаг («Телефон»): курсор уже стоит в поле телефона — до всякого ввода", async ({ page }) => {
    await podmenitServer(page);
    await page.goto("/admin/vhod", { waitUntil: "load" });
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Вход в «Админ»");
    await expect(page.getByLabel("Телефон")).toBeFocused();
  });

  test("отсчёт «ещё раз» идёт по секунде: за 500 мс число то же, за 1000 мс — на единицу меньше, за три секунды — на три (не чаще и не реже раза в секунду)", async ({ page }) => {
    await podmenitServer(page);
    await page.clock.install();
    await kodOshibka(page);
    const otschet = page.getByRole("status");
    // Часы тикаем короткими шагами с настоящей паузой: отсчёт — цепочка setTimeout по одному тику, а React дорисовывает тик только между шагами
    // (залп runFor(1000) прокручивает цепочку с шагом 500 мс в один тик — поэтому проверка на одном большом шаге такую поломку не видит).
    const idti = async (ms: number) => {
      await page.clock.runFor(ms);
      await page.waitForTimeout(150);
    };
    await expect(otschet).toContainText("через 60");
    await idti(500);
    await expect(otschet, "за 500 мс отсчёт не меняется").toContainText("через 60");
    await idti(500);
    await expect(otschet, "за 1000 мс — на единицу").toContainText("через 59");
    await idti(1000);
    await expect(otschet).toContainText("через 58");
    await idti(1000);
    await expect(otschet, "за три секунды — на три").toContainText("через 57");
  });

  test("правка поля убирает красную строку и подсветку, введённое остаётся", async ({ page }) => {
    await podmenitServer(page);
    await kodOshibka(page);
    await pole(page).fill("12345");
    await expect(oshibka(page)).toHaveCount(0);
    await expect(pole(page)).not.toHaveAttribute("aria-invalid", "true");
    await expect(pole(page)).toHaveValue("12345");
  });

  test("вторая попытка тоже неверная — ошибка снова, проверок две, без зависания", async ({ page }) => {
    const vyzovy = await podmenitServer(page);
    await kodOshibka(page);
    await pole(page).fill("654321");
    await expect(oshibka(page)).toHaveText(NEVERNYJ);
    expect(vyzovy.filter((v) => v.action === "verify").map((v) => v.code)).toEqual(["123456", "654321"]);
    await expect(page.getByRole("button", { name: "Войти", exact: true })).toBeEnabled();
  });

  test("неполный и пустой код не уходят на сервер: «Код — это 6 цифр.» и «Введите 6 цифр кода.»", async ({ page }) => {
    const vyzovy = await podmenitServer(page);
    await dojtiDoKoda(page);
    await pole(page).fill("12345");
    await page.getByRole("button", { name: "Войти", exact: true }).click();
    await expect(oshibka(page)).toHaveText("Код — это 6 цифр.");
    await pole(page).fill("");
    await page.getByRole("button", { name: "Войти", exact: true }).click();
    await expect(oshibka(page)).toHaveText("Введите 6 цифр кода.");
    expect(vyzovy.filter((v) => v.action === "verify"), "проверок кода ушло").toHaveLength(0);
  });

  test("буквы и знаки в поле не попадают: остаются только цифры", async ({ page }) => {
    const vyzovy = await podmenitServer(page);
    await dojtiDoKoda(page);
    await pole(page).pressSequentially("1a2-3b");
    await expect(pole(page)).toHaveValue("123");
    expect(vyzovy.filter((v) => v.action === "verify")).toHaveLength(0);
  });

  test("сбой сервера при проверке (500) — «Не получилось…», а не «Неверный код»: человек не думает, что ошибся кодом", async ({ page }) => {
    await podmenitServer(page, { proverka: { status: 500, body: { error: "server" } } });
    await dojtiDoKoda(page);
    await pole(page).fill("123456");
    await expect(oshibka(page)).toHaveText("Не получилось. Попробуйте ещё раз.");
    await expect(oshibka(page)).not.toContainText("Неверный код");
  });

  test("«Отправить код ещё раз»: до конца 60 секунд — отсчёт, потом кнопка; нажатие — второй запрос кода, шаг тот же, ошибка сброшена", async ({ page }) => {
    const vyzovy = await podmenitServer(page);
    await page.clock.install();
    await kodOshibka(page);
    await expect(page.getByRole("status")).toContainText("Отправить код ещё раз можно через");
    await expect(page.getByRole("button", { name: "Отправить код ещё раз" })).toHaveCount(0);
    // Часы тикаем по одной секунде с короткой настоящей паузой: отсчёт на странице — цепочка setTimeout по одному тику, и в боевой сборке (`pnpm start`, как в CI)
    // React не успевает дорисовать секунду, если прокрутить минуту залпом (на `next dev` залп проходил, на боевой сборке кнопка за 62 с не появлялась).
    const tik = async (n: number) => {
      for (let i = 0; i < n; i++) {
        await page.clock.runFor(1000);
        await page.waitForTimeout(25);
      }
    };
    await tik(30);                                   // середина минуты: отсчёт идёт и показывает «через 30», кнопки ещё нет (ловит отсчёт короче 60 секунд)
    await expect(page.getByRole("status")).toContainText("через 30");
    await expect(page.getByRole("button", { name: "Отправить код ещё раз" })).toHaveCount(0);
    await tik(31);
    const eshche = page.getByRole("button", { name: "Отправить код ещё раз" });
    await expect(eshche).toBeVisible();
    await eshche.click();
    await expect.poll(() => vyzovy.filter((v) => v.action === "request").length, { message: "запросов кода" }).toBe(2);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Введите код из Телеграма");
    await expect(page.getByRole("status")).toContainText("Отправить код ещё раз можно через");
  });

  test("«Изменить номер» возвращает на форму с телефоном, красной строки нет", async ({ page }) => {
    await podmenitServer(page);
    await kodOshibka(page);
    await page.getByRole("button", { name: "Изменить номер" }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Вход в «Админ»");
    await expect(oshibka(page)).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Получить код в Телеграме" })).toBeVisible();
  });

  test("«Войти постоянным кодом» открывает шаг постоянного кода, красной строки нет", async ({ page }) => {
    await podmenitServer(page);
    await kodOshibka(page);
    await page.getByRole("button", { name: "Войти постоянным кодом" }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Вход постоянным кодом");
    await expect(oshibka(page)).toHaveCount(0);
  });
});

// ───────────────────────── права: кто видит и что даёт ручка ─────────────────────────

test.describe("Вход в Админ · kod-oshibka · права", () => {
  test("без входа /admin/vhod открыт всем: форма есть, ни слова из закрытых разделов «Админа»", async ({ page }) => {
    const r = await page.goto("/admin/vhod", { waitUntil: "load" });
    expect(r?.status()).toBe(200);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Вход в «Админ»");
    const tekst = await page.locator("body").innerText();
    for (const slovo of ["Партнёры", "Магазины", "Счета", "Выйти"]) expect(tekst, `«${slovo}» виден без входа`).not.toContain(slovo);
  });

  test("чужая cookie входа не пускает: страница входа остаётся, в «Партнёры» не переводит", async ({ browser, baseURL }) => {
    const chuzhaya = `${Date.now() + 3_600_000}.${"0".repeat(64)}`;
    const ctx = await browser.newContext({
      baseURL,
      storageState: { cookies: [{ name: "lk_admin", value: chuzhaya, domain: new URL(baseURL!).hostname, path: "/", httpOnly: true, secure: false, sameSite: "Lax", expires: -1 }], origins: [] },
    });
    const page = await ctx.newPage();
    await page.goto("/admin/vhod", { waitUntil: "load" });
    expect(new URL(page.url()).pathname).toBe("/admin/vhod");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Вход в «Админ»");
    await ctx.close();
  });

  test("настоящая ручка /admin/enter: чужой Origin — 403, мусорное тело и неизвестное действие — 400, вид кода не проверяется", async ({ request, baseURL }) => {
    const dannye = { action: "verify", phone: TEL, code: "123456", kind: "tg" };
    const chuzhoj = await request.post("/admin/enter", { data: dannye, headers: { Origin: "https://evil.example" } });
    expect(chuzhoj.status(), "чужой Origin").toBe(403);
    const svoj = { Origin: baseURL! };
    const musor = await request.post("/admin/enter", { data: "не json", headers: { ...svoj, "Content-Type": "text/plain" } });
    expect(musor.status(), "мусорное тело").toBe(400);
    const neizv = await request.post("/admin/enter", { data: { action: "delete", phone: TEL }, headers: svoj });
    expect(neizv.status(), "неизвестное действие").toBe(400);
    const vid = await request.post("/admin/enter", { data: { ...dannye, kind: "root" }, headers: svoj });
    expect(vid.status(), "неизвестный вид кода").toBe(400);
    for (const r of [chuzhoj, musor, neizv, vid]) {
      expect(r.headers()["set-cookie"], "cookie входа не выдана").toBeUndefined();
      expect(r.headers()["cache-control"]).toContain("no-store");
    }
  });

  test("старая ссылка GET /admin/enter не читает ключ и ведёт на форму", async ({ request }) => {
    const r = await request.get("/admin/enter?o=секрет", { maxRedirects: 0 });
    expect(r.status()).toBe(303);
    expect(r.headers()["location"]).toBe("/admin/vhod");
    expect(r.headers()["set-cookie"]).toBeUndefined();
  });

  test.fixme("настоящий сервер на неверный код отвечает 401 «bad», на закрытый вход — 429: нужна тестовая база с подключённым админом", async ({ request, baseURL }) => {
    // Причина: verifyAdminCode читает базу (админ по телефону, счётчик ошибок). Пустая тестовая база без админа отвечает сбоем, а заводить админа с выдуманным телефоном нельзя
    // до фикстуры ролей (план №139, Z3052/Z3844 ещё не приняты). Тело готово — когда фикстура будет, заменить test.fixme на test и подставить телефон админа из фикстуры.
    const r = await request.post("/admin/enter", { data: { action: "verify", phone: TEL, code: "000000", kind: "tg" }, headers: { Origin: baseURL! } });
    expect(r.status()).toBe(401);
    expect(await r.json()).toMatchObject({ error: "bad" });
  });
});

// ───────────────────────── ширины и доступность ─────────────────────────

test.describe("Вход в Админ · kod-oshibka · ширины, доступность, кадры", () => {
  for (const w of SHIRINY) {
    test(`${w} px: без прокрутки вбок, всё в пределах экрана, кнопки не ниже 44 px на телефоне, кадр`, async ({ page }, testInfo) => {
      await page.setViewportSize({ width: w, height: w < 700 ? 800 : 900 });
      await podmenitServer(page);
      await kodOshibka(page);
      expect(await vbok(page), `прокрутка вбок на ${w}`).toBeLessThanOrEqual(0);
      const vidimoe = [oshibka(page), pole(page), page.getByRole("button", { name: "Войти", exact: true }), page.getByRole("button", { name: "Изменить номер" }), page.getByRole("button", { name: "Войти постоянным кодом" })];
      for (const el of vidimoe) {
        const b = await el.boundingBox();
        expect(b, "элемент виден").not.toBeNull();
        expect(b!.x, "левый край").toBeGreaterThanOrEqual(0);
        expect(b!.x + b!.width, "правый край").toBeLessThanOrEqual(w);
      }
      if (w === 375) {
        for (const name of ["Войти", "Изменить номер", "Войти постоянным кодом"]) {
          const b = await page.getByRole("button", { name, exact: true }).boundingBox();
          expect(b!.height, `высота «${name}» на 375`).toBeGreaterThanOrEqual(44);
        }
        expect((await pole(page).boundingBox())!.height, "высота поля на 375").toBeGreaterThanOrEqual(44);
      }
      await kadr(page, testInfo, `kod-oshibka-${w}`);
    });
  }

  test("доступность: у поля есть имя и подсказки для ввода, красная строка — role alert, у каждой кнопки есть имя", async ({ page }) => {
    await podmenitServer(page);
    await kodOshibka(page);
    const p = pole(page);
    await expect(p).toHaveAttribute("autocomplete", "one-time-code");
    await expect(p).toHaveAttribute("inputmode", "numeric");
    await expect(p).toHaveAttribute("maxlength", "6");
    await expect(oshibka(page)).toBeVisible();
    const imena = await page.getByRole("button").evaluateAll((els) => els.map((e) => (e.getAttribute("aria-label") ?? e.textContent ?? "").trim()));
    expect(imena.length, "кнопок на шаге (Войти, Изменить номер, Войти постоянным кодом; «Открыть бота» есть только при заданной ссылке на бота)").toBeGreaterThanOrEqual(3);
    for (const n of imena) expect(n.length, "у кнопки нет имени").toBeGreaterThan(0);
  });

  test("фокус: после неверного кода остаётся в поле; Tab идёт «Войти» → отсчёт/«ещё раз» → «Изменить номер» → «Войти постоянным кодом»; Enter в поле отправляет форму", async ({ page }) => {
    const vyzovy = await podmenitServer(page);
    await kodOshibka(page);
    await expect(pole(page)).toBeFocused();
    await page.keyboard.press("Tab");
    await expect(page.getByRole("button", { name: "Войти", exact: true })).toBeFocused();
    await page.keyboard.press("Tab");
    await expect(page.getByRole("button", { name: "Изменить номер" })).toBeFocused();   // отсчёт — обычный текст, в порядок Tab не входит
    await page.keyboard.press("Tab");
    await expect(page.getByRole("button", { name: "Войти постоянным кодом" })).toBeFocused();
    await pole(page).fill("12345");
    await pole(page).press("Enter");
    await expect(oshibka(page)).toHaveText("Код — это 6 цифр.");
    expect(vyzovy.filter((v) => v.action === "verify")).toHaveLength(1);              // только первая, шестизначная
  });

  test.fixme("тексты шага и ошибки — дословно по макету (vhod/kod-oshibka)", async ({ page }) => {
    // Причина: в коде формы (components/lk/LoginForm.tsx) тексты другие — заголовок «Введите код из Телеграма», поле «Код из Телеграма или постоянный код»,
    // кнопка «Открыть бота в Телеграме», ошибка «…или введите постоянный код.». Править код не наша задача (это тип Б, №853); когда тексты совпадут — заменить test.fixme на test.
    await podmenitServer(page);
    await dojtiDoKoda(page);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Код из Телеграма");
    await expect(page.getByLabel("Код", { exact: true })).toBeVisible();
    await pole(page).fill("123456");
    await expect(oshibka(page)).toHaveText("Неверный код. Проверьте код из бота или введите постоянный.");
  });
});
