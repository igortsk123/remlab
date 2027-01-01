import { createHmac, hkdfSync } from "node:crypto";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { expect, test, type BrowserContext, type Page, type TestInfo } from "@playwright/test";
import postgres from "postgres";
import { TRIAL_DB, TRIAL_ETAZHI_BASE, TRIAL_ETAZHI_OWN_KEY } from "../../trial-env";

// План Астры «ЛК», задача №519 (тип В, M3, состояние s-nenajdeno): «Админ → Ссылки покупателей» — «Ничего не нашлось».
// Экран уже работает (`components/usage/SsylkiView.tsx`, `lib/usage/admin-view.ts` modeOf): ответ без ссылок при включённом фильтре.
// Состояние получаем НАСТОЯЩИМ путём — пустая тестовая база + период «7 дней» (и, в одной проверке, настоящая строка в `partners`); ответы не подменяем, данных не выдумываем.
// Слова — из макета (`maket-vse/sverka-en-dannye/izvlecheno.json`, ключ m3, состояние s-nenajdeno) и из кода страницы; где страница расходится с макетом — это проверка «как сейчас», расхождение названо в тексте.
// Сервер — тот же, что у e2e Этажей (порт 3002: тестовая база + ключ владельца); вход Админа — cookie, подписанная так же, как `lib/admin/session.ts`, ключом этого теста.
// Кадры: папка `M3_SNIMKI` (если задана) и вложения отчёта Playwright. Без TEST_DATABASE_URL — пропуск.
test.skip(!TRIAL_DB, "нужна TEST_DATABASE_URL");
test.describe.configure({ mode: "serial" });

const BASE = TRIAL_ETAZHI_BASE;
const PAGE_URL = "/admin/ssylki-pokupatelej";
const API_URL = "/api/usage/admin";
const PARTNER = { id: "e2e-m3-s-nenajdeno", name: "Тест M3 Ссылки" };
const WIDTHS = [{ w: 375, h: 667 }, { w: 768, h: 1024 }, { w: 1600, h: 900 }, { w: 1920, h: 1080 }];

// ── вход Админа: cookie `lk_admin` = `<до когда, мс>.<маска телефона, base64url>.<hmac>`; ключ — HKDF от ключа владельца с меткой admin-session ──
const adminKey = () => Buffer.from(hkdfSync("sha256", TRIAL_ETAZHI_OWN_KEY, "remlab-secret-derive-v1", "admin-session", 32)).toString("hex");
function adminToken(until: number): { value: string; mac: string } {
  const who = Buffer.from("+7 900 ***-**-00", "utf8").toString("base64url");
  const mac = createHmac("sha256", adminKey()).update(`lk-admin|${until}|${who}`).digest("hex");
  return { value: `${until}.${who}.${mac}`, mac };
}
async function vojti(context: BrowserContext, value: string) {
  await context.addCookies([{ name: "lk_admin", value, url: BASE }]);
}
const futureToken = () => adminToken(Date.now() + 3_600_000);

let pg: ReturnType<typeof postgres>;
test.beforeAll(async () => {
  pg = postgres(TRIAL_DB!, { max: 2, onnotice: () => undefined });
  // база должна быть пустой по ссылкам и визитам: иначе «ничего не нашлось» — не то состояние; чужое не трогаем и не удаляем — падаем с причиной
  const [n] = await pg<{ n: number }[]>`select count(*)::int as n from usage_jobs_v`;
  expect(n?.n, "в тестовой базе уже есть ссылки покупателей — состояние «ничего не нашлось» на ней не получить без удаления чужого").toBe(0);
  await pg`insert into partners (id, name) values (${PARTNER.id}, ${PARTNER.name}) on conflict (id) do nothing`;
});
test.afterAll(async () => {
  await pg?.unsafe("delete from partners where id = $1", [PARTNER.id]);
  await pg?.end();
});

// ── помощники ──
const snimok = async (page: Page, testInfo: TestInfo, name: string) => {
  const file = `${name}.png`;
  const dir = process.env.M3_SNIMKI ? process.env.M3_SNIMKI : testInfo.outputPath("kadry");
  mkdirSync(dir, { recursive: true });
  const p = path.join(dir, file);
  await page.screenshot({ path: p, fullPage: true });
  await testInfo.attach(file, { path: p, contentType: "image/png" });
  if (process.env.M3_B64 && name.endsWith("-375")) console.log("KADR375 " + (await page.screenshot({ fullPage: true, type: "jpeg", quality: 35 })).toString("base64"));
};
const open = async (page: Page) => {
  const r = await page.goto(`${BASE}${PAGE_URL}`);
  expect(r?.status(), "страница открылась для вошедшего Админа").toBe(200);
  await expect(page.getByRole("heading", { level: 1, name: "Ссылки покупателей" })).toBeVisible();
  // первый ответ пришёл: на пустой базе и без фильтров — «пусто впервые»
  await expect(page.getByRole("heading", { level: 2, name: "Здесь появятся визиты покупателей" })).toBeVisible();
};
const period = (page: Page, label: string) => page.getByRole("combobox", { name: "Период" }).selectOption({ label });
/** Дошли до состояния: период «7 дней» на пустой базе. */
const toState = async (page: Page) => {
  await open(page);
  await period(page, "7 дней");
  await expect(page.getByRole("heading", { level: 2, name: "Ничего не нашлось" })).toBeVisible();
};
const chip = (page: Page, label: string) => page.getByRole("button", { name: `Убрать фильтр ${label}` });
const emptyTitle = (page: Page) => page.getByRole("heading", { level: 2, name: "Ничего не нашлось" });
const firstEmptyTitle = (page: Page) => page.getByRole("heading", { level: 2, name: "Здесь появятся визиты покупателей" });

test.describe("M3 · s-nenajdeno · Ссылки покупателей — «Ничего не нашлось»", () => {
  test.beforeEach(async ({ context }) => { await vojti(context, futureToken().value); });

  test("слова состояния: как в макете, сводка по нулям, одно действие «Сбросить фильтры»", async ({ page }) => {
    await toState(page);
    // макет: заголовок, подпись, «0 ссылок», «Ничего не нашлось», «Возьмите период длиннее или сбросьте фильтры.», «Сбросить фильтры»
    await expect(page.getByText("0 ссылок", { exact: true })).toBeVisible();
    await expect(chip(page, "7 дней")).toBeVisible();   // чип периода (в макете «7 дней ×»)
    // страница говорит причину по фильтрам: «За 7 дней нет опубликованных ссылок. Тестовые не считаются.» — макет короче («Возьмите период длиннее или сбросьте фильтры.»); фиксируем, как есть
    await expect(page.getByText("За 7 дней нет опубликованных ссылок. Тестовые не считаются.", { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "Сбросить фильтры" })).toBeVisible();
    // в этом состоянии нет цифр и таблицы: плиток, воронки, графика, таблицы ссылок
    for (const t of ["Визитов", "Воронка", "Визиты по дням"]) await expect(page.getByText(t, { exact: true })).toHaveCount(0);
    await expect(page.getByRole("table")).toHaveCount(0);
    await expect(firstEmptyTitle(page)).toHaveCount(0);
    for (const t of ["Не получилось загрузить", "Не удалось обновить"]) await expect(page.getByText(t)).toHaveCount(0);   // это не ошибка
  });

  test("слова с компанией: «У «…» за 7 дней нет опубликованных ссылок»", async ({ page }) => {
    await open(page);
    await page.getByRole("combobox", { name: "Компания" }).selectOption({ label: PARTNER.name });
    await expect(page.getByText(`У «${PARTNER.name}» за 30 дней нет опубликованных ссылок. Тестовые не считаются.`, { exact: true })).toBeVisible();
    await period(page, "7 дней");
    await expect(page.getByText(`У «${PARTNER.name}» за 7 дней нет опубликованных ссылок. Тестовые не считаются.`, { exact: true })).toBeVisible();
    await expect(chip(page, PARTNER.name)).toBeVisible();
    await expect(chip(page, "7 дней")).toBeVisible();
    await expect(page.getByRole("combobox", { name: "Агент" })).toBeEnabled();   // с компанией список агентов открывается
  });

  test("действия: «Сбросить фильтры», чипы «×», «Сбросить», «Считать тестовые»", async ({ page }) => {
    // 1) кнопка в карточке возвращает всё как было: фильтры сняты, «пусто впервые»
    await toState(page);
    await page.getByRole("button", { name: "Сбросить фильтры" }).click();
    await expect(firstEmptyTitle(page)).toBeVisible();
    await expect(page.getByRole("combobox", { name: "Период" })).toHaveValue("30");
    await expect(page.getByRole("combobox", { name: "Компания" })).toHaveValue("");
    await expect(chip(page, "7 дней")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Сбросить", exact: true })).toHaveCount(0);
    // 2) «×» на чипе периода возвращает 30 дней: фильтров нет — снова «пусто впервые»
    await period(page, "7 дней");
    await expect(emptyTitle(page)).toBeVisible();
    await chip(page, "7 дней").click();
    await expect(firstEmptyTitle(page)).toBeVisible();
    await expect(page.getByRole("combobox", { name: "Период" })).toHaveValue("30");
    // 3) «Сбросить» в строке фильтров — то же, что кнопка в карточке (с двумя фильтрами сразу)
    await page.getByRole("combobox", { name: "Компания" }).selectOption({ label: PARTNER.name });
    await period(page, "90 дней");
    await expect(emptyTitle(page)).toBeVisible();
    await page.getByRole("button", { name: "Сбросить", exact: true }).click();
    await expect(firstEmptyTitle(page)).toBeVisible();
    await expect(page.getByRole("combobox", { name: "Компания" })).toHaveValue("");
    await expect(page.getByRole("combobox", { name: "Период" })).toHaveValue("30");
    // 4) «Считать тестовые»: включили — это тоже фильтр (чип «с тестовыми»), текст без «Тестовые не считаются.»; выключили чипом — снова «пусто впервые»
    await page.getByText("Считать тестовые", { exact: true }).click();
    await expect(emptyTitle(page)).toBeVisible();
    await expect(page.getByText("За 30 дней нет опубликованных ссылок.", { exact: true })).toBeVisible();
    await expect(chip(page, "с тестовыми")).toBeVisible();
    await chip(page, "с тестовыми").click();
    await expect(firstEmptyTitle(page)).toBeVisible();
  });

  test("запрос уходит с выбранным периодом и компанией и не шлёт лишнего", async ({ page }) => {
    await open(page);
    const ask = page.waitForRequest((r) => r.url().includes(API_URL) && new URL(r.url()).searchParams.get("partner") === PARTNER.id && !!new URL(r.url()).searchParams.get("from"));
    await page.getByRole("combobox", { name: "Компания" }).selectOption({ label: PARTNER.name });
    const u = new URL((await ask).url());
    expect(u.searchParams.get("agent"), "агента не выбирали").toBeNull();
    expect(u.searchParams.get("test"), "тестовые не включали").toBeNull();
    const day = (d: Date) => d.toISOString().slice(0, 10);
    expect(u.searchParams.get("to")).toBe(day(new Date()));
    // период 30 дней: от сегодня минус 29 (сегодня включительно)
    expect(u.searchParams.get("from")).toBe(day(new Date(Date.now() - 29 * 86_400_000)));
  });

  test("права: видит вошедший Админ; без входа, с подделкой, с просроченным и отозванным входом — «нет такой страницы» (404)", async ({ browser }) => {
    const check = async (label: string, value: string | null, want: number) => {
      const ctx = await browser.newContext({ storageState: "e2e/cookies-seen.json" });
      try {
        if (value) await vojti(ctx, value);
        const p = await ctx.newPage();
        const r = await p.goto(`${BASE}${PAGE_URL}`);
        expect(r?.status(), `${label}: страница`).toBe(want);
        const a = await ctx.request.get(`${BASE}${API_URL}?from=${new Date().toISOString().slice(0, 10)}&to=${new Date().toISOString().slice(0, 10)}`);
        expect(a.status(), `${label}: ручка ${API_URL}`).toBe(want);
        if (want === 404) {
          await expect(p.getByText("Ничего не нашлось"), `${label}: экран не виден`).toHaveCount(0);
          await expect(p.getByText("Ссылки покупателей", { exact: true }), `${label}: заголовок экрана не виден`).toHaveCount(0);
        }
      } finally { await ctx.close(); }
    };
    await check("вошедший Админ", futureToken().value, 200);
    await check("без входа", null, 404);
    await check("подделка (подпись из нулей)", `${Date.now() + 3_600_000}.${"0".repeat(64)}`, 404);
    await check("подпись не тем ключом", (() => { const t = futureToken().value.split("."); return `${t[0]}.${t[1]}.${"a".repeat(64)}`; })(), 404);
    await check("просроченный вход", adminToken(Date.now() - 1000).value, 404);
    const rev = futureToken();
    await pg`insert into admin_revoked_sessions (mac, until_ms) values (${rev.mac}, ${Date.now() + 3_600_000})`;
    try { await check("отозванный «Выйти» вход", rev.value, 404); }
    finally { await pg`delete from admin_revoked_sessions where mac = ${rev.mac}`; }
  });

  for (const v of WIDTHS) {
    test(`ширина ${v.w}: без горизонтальной прокрутки, цели нажатия, подписи, кадр`, async ({ page }, testInfo) => {
      await page.setViewportSize({ width: v.w, height: v.h });
      await toState(page);
      const noScroll = () => page.evaluate(() => ({ doc: document.documentElement.scrollWidth, body: document.body.scrollWidth, win: window.innerWidth }));
      const s = await noScroll();
      expect(s.doc, `страница шире окна: ${JSON.stringify(s)}`).toBeLessThanOrEqual(s.win);
      expect(s.body, `тело шире окна: ${JSON.stringify(s)}`).toBeLessThanOrEqual(s.win);
      // карточка состояния целиком в окне (не выезжает вправо и не обрезана слева)
      const card = await page.getByRole("heading", { level: 2, name: "Ничего не нашлось" }).evaluate((h) => { const r = (h.closest(".card") ?? h).getBoundingClientRect(); return { l: r.left, r: r.right }; });
      expect(card.l, "карточка слева").toBeGreaterThanOrEqual(0);
      expect(card.r, "карточка справа").toBeLessThanOrEqual(v.w);
      // подписи: у каждой кнопки, ссылки, списка и флажка на странице есть имя
      const bezImeni = await page.evaluate(() => {
        const bad: string[] = [];
        document.querySelectorAll<HTMLElement>("button, a[href], select, input:not([type=hidden]), [role=button], [role=checkbox]").forEach((el) => {
          const r = el.getBoundingClientRect();
          const st = getComputedStyle(el);
          if (st.display === "none" || st.visibility === "hidden") return;
          const viaLabel = (el as HTMLInputElement).labels ? Array.from((el as HTMLInputElement).labels ?? []).map((l) => l.textContent ?? "").join(" ") : "";
          const by = (el.getAttribute("aria-labelledby") ?? "").split(" ").map((i) => document.getElementById(i)?.textContent ?? "").join(" ");
          const name = [el.getAttribute("aria-label"), by, viaLabel, el.textContent, el.getAttribute("title")].map((x) => (x ?? "").trim()).find(Boolean);
          if (!name && (r.width > 0 || r.height > 0)) bad.push(`${el.tagName.toLowerCase()}${el.className ? "." + String(el.className).split(" ")[0] : ""}`);
        });
        return bad;
      });
      expect(bezImeni, "элементы без подписи").toEqual([]);
      // «Сбросить фильтры» — 44 px на ВСЕХ ширинах: в макете m3 `.btn{min-height:44px}` без исключений, в коде — своя min-h-11 у этой кнопки
      // (кнопка size md сама по себе 40 px). На 768–1920 её держит только своя min-h-11 — убрать её или сжать кнопку → падает здесь.
      const sbros = await page.getByRole("button", { name: "Сбросить фильтры" }).boundingBox();
      expect(sbros, "«Сбросить фильтры» видна").not.toBeNull();
      expect(sbros!.height, `«Сбросить фильтры» на ${v.w}: высота как в макете, 44 px`).toBeGreaterThanOrEqual(43.5);
      // на телефоне цели ≥ 44 (общее правило celi44): × на чипе, «Сбросить» и три списка фильтров. Списки size md сами по себе ниже 44 —
      // их держит ТОЛЬКО общее правило (components/base/celi44.ts по метке data-celi44 в раскладке Админа): выключить правило или метку → падает здесь.
      if (v.w <= 425) {
        expect(await page.locator("[data-celi44]").count(), "на странице есть метка общего правила data-celi44").toBeGreaterThan(0);
        const celi: [string, ReturnType<Page["getByRole"]>][] = [
          ["× на чипе «7 дней»", chip(page, "7 дней")],
          ["«Сбросить»", page.getByRole("button", { name: "Сбросить", exact: true })],
          ["список «Компания»", page.getByRole("combobox", { name: "Компания" })],
          ["список «Агент»", page.getByRole("combobox", { name: "Агент" })],
          ["список «Период»", page.getByRole("combobox", { name: "Период" })],
        ];
        for (const [name, loc] of celi) {
          const b = await loc.boundingBox();
          expect(b, `${name} виден`).not.toBeNull();
          expect(b!.height, `${name}: высота цели нажатия на телефоне`).toBeGreaterThanOrEqual(43.5);
        }
      }
      await snimok(page, testInfo, `s-nenajdeno-${v.w}`);
    });
  }

  test("с клавиатуры: Tab доходит до «Сбросить фильтры», фокус виден, Enter сбрасывает", async ({ page }) => {
    await toState(page);
    await page.locator("body").click({ position: { x: 1, y: 1 } });
    await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
    let found = false;
    const order: string[] = [];
    for (let i = 0; i < 90 && !found; i++) {
      await page.keyboard.press("Tab");
      const a = await page.evaluate(() => {
        const el = document.activeElement as HTMLElement | null;
        if (!el || el === document.body) return null;
        const st = getComputedStyle(el);
        return { text: (el.getAttribute("aria-label") ?? el.textContent ?? "").trim().slice(0, 40), visible: st.outlineStyle !== "none" && parseFloat(st.outlineWidth) > 0 || (st.boxShadow !== "none" && st.boxShadow !== "") , focusVisible: el.matches(":focus-visible") };
      });
      if (!a) continue;
      order.push(a.text);
      if (a.text === "Сбросить фильтры") {
        found = true;
        expect(a.focusVisible, "фокус с клавиатуры — :focus-visible").toBe(true);
        expect(a.visible, "у сфокусированной кнопки есть видимая обводка или тень").toBe(true);
      }
    }
    expect(found, `Tab не дошёл до «Сбросить фильтры»; порядок: ${order.join(" → ")}`).toBe(true);
    // порядок по странице: фильтры раньше кнопки, чип периода и «Сбросить» — тоже раньше неё
    const iBtn = order.indexOf("Сбросить фильтры");
    for (const t of ["Период", "Убрать фильтр 7 дней", "Сбросить"]) expect(order.indexOf(t), `«${t}» в порядке Tab (${order.join(" → ")})`).toBeGreaterThanOrEqual(0);
    expect(order.indexOf("Период")).toBeLessThan(iBtn);
    expect(order.indexOf("Убрать фильтр 7 дней")).toBeLessThan(iBtn);
    await page.keyboard.press("Enter");
    await expect(firstEmptyTitle(page)).toBeVisible();
    await expect(page.getByRole("combobox", { name: "Период" })).toHaveValue("30");
  });
});
