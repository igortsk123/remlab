import { readFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page, type TestInfo } from "@playwright/test";

// Z3155 (план Астры №858, тип В): независимая e2e-проверка уже работающего экрана «Вход в Админ», состояние «бот» (`bot`, шаг «Подключите бота»).
// Экран — `components/lk/LoginForm.tsx` (шаг `bot`), страница `/admin/vhod`. Код экрана не меняем. Строки состояния — `maket-vse/sverka-en-dannye/izvlecheno.json` (ключ vhod, bot).
//
// Главное про это состояние: сервер его больше НЕ отдаёт (`app/api/lk/login/route.ts`: «`need_bot` сервер больше не отдаёт: он выдавал настоящий телефон без бота», дыра 5, Z130).
// Экран умеет его показать, но живой сервер до него не доведёт ни с каким телефоном. Поэтому здесь ответ `/admin/enter` с `state: "need_bot"` ПОДМЕНЯЕТСЯ в браузере
// (`page.route` + `route.fulfill`): в базу ничего не пишется, настоящих людей и кодов нет, телефон — выдуманный «+7 900 555-01-02».
// Z3888 (доделка): НИ ОДИН запрос этого файла не доходит до настоящего `/admin/enter` и `/api/lk/login` — в каждом тесте стоит страж (beforeEach): неподменённый запрос
// обрывается и валит тест (afterEach), так что в счётчик попыток ничего не пишется даже в CI с базой. Что сервер `need_bot` и правда не отдаёт, держит последняя проверка —
// ТОЛЬКО ЧТЕНИЕМ кода (без запросов и без записи): все `return` запроса кода — «sent» или «no_bot».
// Запуск: только на cpu1 — `pnpm build && E2E_PORT=43155 LK_TG_OUTBOX=/tmp/z3155-outbox pnpm exec playwright test e2e/lk/vhod/bot.spec.ts` (свой порт, базы не нужно).
// `E2E_KADRY_STDOUT=1` — кадры каждой ширины ещё и строками `KADR …` в вывод (cpu1 файлы не возвращает).

const TELEFON = "+7 900 555-01-02";   // выдуманный, как в других сквозных проверках
const ZAGOLOVOK_BOT = "Подключите Телеграм-бота";
const ZAGOLOVOK_FORMA = "Вход в «Админ»";
const BOT_LABEL = "@Remlabenter_bot";
/** Ссылка «Открыть бота» есть, только если сервер знает бота: `LK_TG_TOKEN` или `LK_TG_OUTBOX` (`lkTgLink`). */
const BOT_ESTX = Boolean((process.env.LK_TG_OUTBOX ?? "").trim() || (process.env.LK_TG_TOKEN ?? "").trim());

type Otvet = { status: number; json: unknown };
const NEED_BOT: Otvet = { status: 200, json: { state: "need_bot" } };

/** Запросы на настоящие ручки входа, которые тест не подменил: страж их обрывает и записывает. */
const nepodmenennye: string[] = [];

test.beforeEach(async ({ page }) => {
  nepodmenennye.length = 0;
  // Страж регистрируется ПЕРВЫМ, а подмена теста — позже: у Playwright позднее правило главнее, поэтому подменённые запросы страж не видит, а неподменённые — обрывает.
  await page.route(/\/(admin\/enter|api\/lk\/login)(\?.*)?$/, async (route) => {
    nepodmenennye.push(`${route.request().method()} ${new URL(route.request().url()).pathname}`);
    await route.abort("blockedbyclient");
  });
});

test.afterEach(() => {
  expect(nepodmenennye, "запрос на настоящую ручку входа не подменён (в счётчик попыток писать нельзя)").toEqual([]);
});

/** Подменяет ответы `/admin/enter`: n-й запрос получает n-й ответ (последний повторяется). Возвращает тела запросов. */
async function podmenit(page: Page, otvety: Otvet[]): Promise<Array<Record<string, unknown>>> {
  const zaprosy: Array<Record<string, unknown>> = [];
  await page.route("**/admin/enter", async (route) => {
    zaprosy.push(route.request().postDataJSON() as Record<string, unknown>);
    const o = otvety[Math.min(zaprosy.length - 1, otvety.length - 1)] ?? NEED_BOT;
    await route.fulfill({ status: o.status, contentType: "application/json", body: JSON.stringify(o.json) });
  });
  return zaprosy;
}

/** Открывает форму, вводит телефон, просит код — и ждёт шаг «бот». */
async function otkrytBot(page: Page, otvety: Otvet[] = [NEED_BOT]) {
  const zaprosy = await podmenit(page, otvety);
  await page.goto("/admin/vhod", { waitUntil: "networkidle" });
  await page.getByLabel("Телефон").fill(TELEFON);
  await page.getByRole("button", { name: "Получить код в Телеграме" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(ZAGOLOVOK_BOT);
  return zaprosy;
}

const primary = (page: Page) => page.getByRole("button", { name: "Готово — получить код" });

/** Кадр ширины: файл в папку результатов + сжатая копия строкой в вывод (E2E_KADRY_STDOUT=1). Пустой кадр — провал. */
async function kadr(page: Page, testInfo: TestInfo, name: string) {
  await page.waitForTimeout(300);
  await page.screenshot({ path: testInfo.outputPath(`${name}.png`) });
  const jpg = await page.screenshot({ type: "jpeg", quality: 45 });
  expect(jpg.length, `кадр ${name} не пустой`).toBeGreaterThan(4000);
  if (process.env.E2E_KADRY_STDOUT === "1") console.log(`KADR ${name} ${jpg.toString("base64")}`);
}

test.describe("Z3155 · «Вход в Админ» · состояние «бот»", () => {
  test("тексты: заголовок, три шага, кнопки и ссылки, бренд «RemLab Админ»", async ({ page }) => {
    const zaprosy = await otkrytBot(page);
    expect(zaprosy).toEqual([{ action: "request", phone: TELEFON }]);   // в запросе — то, что набрано, и действие «запросить код»
    await expect(page.getByText("RemLab Админ", { exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
    await expect(page.getByText("Один раз — чтобы бот знал, куда присылать коды. Номер в боте должен совпадать с тем, который вы дали нам.")).toBeVisible();
    const шаги = page.locator("form ol > li");
    await expect(шаги).toHaveCount(3);
    await expect(шаги.nth(0)).toHaveText(new RegExp(`Откройте в Телеграме бота ${BOT_LABEL}\\.`));
    await expect(шаги.nth(1)).toContainText("Нажмите «Start» (или «Запустить»).");
    await expect(шаги.nth(2)).toContainText("Нажмите «Поделиться номером».");
    await expect(primary(page)).toBeVisible();
    await expect(primary(page)).toBeEnabled();
    await expect(page.getByRole("button", { name: "Изменить номер" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Войти постоянным кодом" })).toBeVisible();
    // чего на этом шаге быть не должно: поле телефона и кода, кнопка запроса кода из первой формы
    await expect(page.getByLabel("Телефон")).toHaveCount(0);
    await expect(page.locator("input")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Получить код в Телеграме" })).toHaveCount(0);
  });

  test("«Открыть бота в Телеграме»: ссылка в новой вкладке на t.me, только если бот известен серверу", async ({ page }) => {
    await otkrytBot(page);
    const ссылка = page.getByRole("link", { name: "Открыть бота в Телеграме" });
    if (!BOT_ESTX) {
      await expect(ссылка, "сервер без LK_TG_TOKEN/LK_TG_OUTBOX — ссылки нет").toHaveCount(0);
      return;
    }
    await expect(ссылка).toBeVisible();
    await expect(ссылка).toHaveAttribute("href", /^https:\/\/t\.me\/[A-Za-z0-9_]+\?start=lk$/);
    await expect(ссылка).toHaveAttribute("target", "_blank");
    expect(await ссылка.getAttribute("rel")).toContain("noopener");
  });

  test("«Изменить номер» — назад к форме телефона, набранный номер остаётся", async ({ page }) => {
    await otkrytBot(page);
    await page.getByRole("button", { name: "Изменить номер" }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(ZAGOLOVOK_FORMA);
    await expect(page.getByLabel("Телефон")).toHaveValue(TELEFON);
    await expect(page.getByRole("button", { name: "Получить код в Телеграме" })).toBeVisible();
  });

  test("«Войти постоянным кодом» — форма постоянного кода, ссылка «Получить код в Телеграме» ещё есть", async ({ page }) => {
    await otkrytBot(page);
    await page.getByRole("button", { name: "Войти постоянным кодом" }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Вход постоянным кодом");
    await expect(page.getByLabel("Постоянный код")).toBeVisible();
    await expect(page.getByLabel("Телефон")).toBeVisible();
    await expect(page.getByRole("button", { name: "Получить код в Телеграме" })).toBeVisible();
  });

  test("«Готово — получить код»: второй запрос на тот же телефон; «код ушёл» — шаг «Введите код из Телеграма»", async ({ page }) => {
    const zaprosy = await otkrytBot(page, [NEED_BOT, { status: 200, json: { state: "sent" } }]);
    await primary(page).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Введите код из Телеграма");
    expect(zaprosy).toEqual([{ action: "request", phone: TELEFON }, { action: "request", phone: TELEFON }]);
  });

  test("«Готово», а бот всё ещё не подключён — остаёмся на шаге «бот», без ошибки и без лишней рамки", async ({ page }) => {
    const zaprosy = await otkrytBot(page, [NEED_BOT]);
    await primary(page).click();
    await expect.poll(() => zaprosy.length).toBe(2);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(ZAGOLOVOK_BOT);
    await expect(page.locator("form [role=alert]")).toHaveCount(0);
    await expect(primary(page)).toBeEnabled();
  });

  test("слишком много попыток (429): плашка со временем, «Готово» неактивна", async ({ page }) => {
    await otkrytBot(page, [NEED_BOT, { status: 429, json: { error: "rate", retryAfterSec: 120 } }]);
    await primary(page).click();
    await expect(page.locator("form [role=alert]")).toHaveText(/^Слишком много попыток\. Вход откроется в \d\d:\d\d\.$/);
    await expect(primary(page)).toBeDisabled();
    await expect(page.getByRole("button", { name: "Изменить номер" })).toBeEnabled();   // выйти из шага можно
  });

  test("сбой сервера (500): «Не получилось. Попробуйте ещё раз.», кнопка снова активна", async ({ page }) => {
    await otkrytBot(page, [NEED_BOT, { status: 500, json: { error: "server" } }]);
    await primary(page).click();
    await expect(page.locator("form [role=alert]")).toHaveText("Не получилось. Попробуйте ещё раз.");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(ZAGOLOVOK_BOT);
    await expect(primary(page)).toBeEnabled();
  });

  for (const w of [375, 768, 1600, 1920]) {
    test(`ширина ${w}: без горизонтальной прокрутки, всё в границах экрана, цели ≥ 44 px (и с общей меткой, и без неё), кадр`, async ({ page }, testInfo) => {
      await page.setViewportSize({ width: w, height: w === 375 ? 667 : 900 });
      await otkrytBot(page);
      const размеры = await page.evaluate(() => ({ прокрутка: document.documentElement.scrollWidth, окно: document.documentElement.clientWidth }));
      expect(размеры.прокрутка, `прокрутка ${размеры.прокрутка} при окне ${размеры.окно}`).toBeLessThanOrEqual(размеры.окно);
      for (const el of await page.locator("form a, form button, form h1, form [role=heading], form ol").all()) {
        const b = await el.boundingBox();
        expect(b, "элемент виден").not.toBeNull();
        expect(b!.x, "слева в экране").toBeGreaterThanOrEqual(0);
        expect(b!.x + b!.width, "справа в экране").toBeLessThanOrEqual(w + 0.5);
      }
      // цели нажатия ≥ 44 px (ui-rules). Две проверки, ОДИНАКОВО строгие на всех четырёх ширинах (Z3888):
      // (1) как видит человек — с общей меткой `data-celi44` страницы входа (на телефоне она сама поднимает цели до 44 px, components/base/celi44.ts);
      // (2) собственная высота каждой цели, БЕЗ этой метки: на 375 метка скрывала бы поломку своего класса цели (min-h-6 вместо min-h-11 на телефоне не видна).
      const vysoty = async () => page.locator("form a, form button").evaluateAll((els) => els.map((e) => ({ name: (e.textContent ?? "").trim(), h: e.getBoundingClientRect().height })));
      const s_metkoj = await vysoty();
      expect(s_metkoj.length, "цели на шаге «бот» найдены").toBeGreaterThanOrEqual(3);
      for (const c of s_metkoj) expect(c.h, `высота цели «${c.name}» (с меткой) на ${w}`).toBeGreaterThanOrEqual(43.5);
      await page.evaluate(() => document.querySelectorAll("[data-celi44]").forEach((e) => e.removeAttribute("data-celi44")));
      const bez_metki = await vysoty();
      expect(bez_metki.map((c) => c.name), "набор целей тот же").toEqual(s_metkoj.map((c) => c.name));
      for (const c of bez_metki) expect(c.h, `собственная высота цели «${c.name}» (без метки) на ${w}`).toBeGreaterThanOrEqual(43.5);
      await kadr(page, testInfo, `bot-${w}`);
    });
  }

  test("доступность: у каждой кнопки и ссылки есть название; одна «1» заголовок; номера шагов скрыты от чтеца; Tab идёт по порядку, фокус виден", async ({ page }) => {
    await otkrytBot(page);
    const имена = await page.locator("form a, form button").evaluateAll((els) => els.map((e) => (e.getAttribute("aria-label") ?? e.textContent ?? "").trim()));
    expect(имена.length).toBeGreaterThanOrEqual(3);
    for (const имя of имена) expect(имя.length, "у кнопки или ссылки пустое название").toBeGreaterThan(0);
    expect(await page.locator("form ol > li [aria-hidden=true]").count(), "цифры шагов скрыты от чтеца").toBe(3);
    // Tab: от заголовка — по порядку «Открыть бота» (если есть) → «Готово» → «Изменить номер» → «Войти постоянным кодом»
    await page.getByRole("heading", { level: 1 }).click();
    const порядок: string[] = [];
    const видимыйФокус: boolean[] = [];
    for (let i = 0; i < (BOT_ESTX ? 4 : 3); i++) {
      await page.keyboard.press("Tab");
      порядок.push(await page.evaluate(() => (document.activeElement?.textContent ?? "").trim()));
      видимыйФокус.push(await page.evaluate(() => { const s = getComputedStyle(document.activeElement as Element); return s.outlineStyle !== "none" && parseFloat(s.outlineWidth) > 0; }));
    }
    expect(порядок).toEqual([...(BOT_ESTX ? ["Открыть бота в Телеграме"] : []), "Готово — получить код", "Изменить номер", "Войти постоянным кодом"]);
    expect(видимыйФокус, "у каждой цели при Tab видна рамка фокуса").toEqual(порядок.map(() => true));
  });

  test("доступ: форма открыта без сессии, не для поисковиков; шаг «бот» по адресу не открыть", async ({ page, request, baseURL }) => {
    const r = await request.get(`${baseURL}/admin/vhod`);
    expect(r.status()).toBe(200);
    expect(await r.text()).toMatch(/<meta name="robots" content="noindex, ?nofollow"/);
    await page.goto("/admin/vhod?step=bot&state=need_bot", { waitUntil: "networkidle" });
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(ZAGOLOVOK_FORMA);   // состояние живёт только в ответе сервера на запрос кода
    await expect(page.getByLabel("Телефон")).toBeVisible();
  });

  test.fixme("доступ: вошедшего администратора с этого экрана уводит в «Партнёры» (`/admin/partners`)", async () => {
    // Причина: для проверки нужна настоящая сессия администратора (пара «телефон:постоянный код» из файла владельца + ключи подписи сессии).
    // На пустой тестовой базе без этих ключей её не получить, а выдуманные данные в рабочую базу заводить нельзя (бриф Z3155).
  });

  test("сервер состояние «бот» не отдаёт (проверка ЧТЕНИЕМ кода, без запросов и без записи): запрос кода возвращает только «sent» или «no_bot»", async () => {
    const читать = (f: string) => readFileSync(path.join(process.cwd(), f), "utf8");
    const безКомментариев = (s: string) => s.split("\n").filter((l) => !l.trim().startsWith("//") && !l.trim().startsWith("*") && !l.trim().startsWith("/*")).join("\n");
    const тело = (src: string, имя: string) => {
      const i = src.indexOf(`export async function ${имя}(`);
      expect(i, `функция ${имя} найдена`).toBeGreaterThanOrEqual(0);
      const j = src.indexOf("\n}\n", i);
      expect(j, `конец функции ${имя}`).toBeGreaterThan(i);
      return src.slice(i, j + 3);
    };
    // у кабинета ещё «rate_limit» (Z3423: не больше 3 запросов кода за 10 минут на вход, ответ 429); «Админ» — прежние два
    for (const [файл, имя, ожидаем] of [["lib/admin/login.ts", "requestAdminCode", ["no_bot", "sent"]], ["lib/lk/login-code.ts", "requestTgCode", ["no_bot", "rate_limit", "sent"]]] as const) {
      const t = безКомментариев(тело(читать(файл), имя));
      const возвраты = [...t.matchAll(/return\s+"([a-z_]+)"/g)].map((m) => m[1]).sort();
      expect([...new Set(возвраты)], `все return в ${имя}`).toEqual([...ожидаем]);
      expect(t, `в ${имя} нет «need_bot»`).not.toContain("need_bot");
    }
    // и сами ручки: ответ экрану берётся только из запроса кода, своего состояния они не добавляют
    const enter = безКомментариев(читать("app/admin/enter/route.ts"));
    expect(enter).toContain("state: await requestAdminCode(");
    expect(enter).not.toContain("need_bot");
    expect(безКомментариев(читать("app/api/lk/login/route.ts"))).not.toContain("need_bot");
  });
});
